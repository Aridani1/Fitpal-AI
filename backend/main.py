import os
import re
import httpx
import json
import datetime
import hashlib
from datetime import UTC
import logging
from fastapi import FastAPI, HTTPException, Depends, status, UploadFile, File
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy.orm import Session
from dotenv import load_dotenv
import asyncio
import queue
import threading
from fastapi.responses import StreamingResponse
from typing import List
from fitness_meals import FITNESS_MEALS, VEGETARIAN_MEALS, MEAL_FRACTION, SNACK_MEALS

load_dotenv()

# Modell-fallback: prøver sterkeste først
GEMINI_MODELS = ['gemini-2.5-flash', 'gemini-2.0-flash', 'gemini-2.0-flash-lite', 'gemini-1.5-flash', 'gemini-1.5-flash-8b']

# Moderne 2026 Google SDK
from google import genai
from google.genai import types
from openai import OpenAI

import models
import schemas
import auth
from database import engine, get_db
import database

logging.basicConfig(level=logging.INFO)

models.Base.metadata.create_all(bind=engine)

# Idempotent in-place migration for columns added after initial table creation.
# create_all() does not ALTER existing tables, so additive columns must be applied here.
def _ensure_user_columns():
    from sqlalchemy import text
    with engine.begin() as conn:
        cols = {row[1] for row in conn.execute(text("PRAGMA table_info(users)")).fetchall()}
        if "profile_data" not in cols:
            conn.execute(text("ALTER TABLE users ADD COLUMN profile_data TEXT DEFAULT '{}'"))
            logging.info("Migration: added users.profile_data column")
        # Migration: meal_recipes.name_lower
        mr_cols = {row[1] for row in conn.execute(text("PRAGMA table_info(meal_recipes)")).fetchall()}
        if "name_lower" not in mr_cols:
            conn.execute(text("ALTER TABLE meal_recipes ADD COLUMN name_lower TEXT"))
            logging.info("Migration: added meal_recipes.name_lower column")
_ensure_user_columns()

# Seed exercise library with base exercises on first startup
def _seed_exercise_library():
    SEED_EXERCISES = {
        "Chest": ["Bench Press", "Incline Dumbbell Press", "Cable Flyes", "Push-Ups", "Dumbbell Chest Press", "Chest Dips"],
        "Back": ["Pull-Ups", "Barbell Rows", "Lat Pulldown", "Seated Cable Row", "Dumbbell Rows", "Face Pulls"],
        "Shoulders": ["Overhead Press", "Lateral Raises", "Front Raises", "Reverse Flyes", "Arnold Press", "Upright Rows"],
        "Biceps": ["Barbell Curls", "Hammer Curls", "Concentration Curls", "Cable Curls", "Incline Dumbbell Curls", "Preacher Curls"],
        "Triceps": ["Tricep Pushdowns", "Overhead Tricep Extension", "Skull Crushers", "Close-Grip Bench Press", "Dips", "Tricep Kickbacks"],
        "Legs": ["Squats", "Leg Press", "Romanian Deadlifts", "Leg Curls", "Calf Raises", "Lunges"],
        "Legs (Quadriceps)": ["Barbell Squats", "Front Squats", "Leg Extensions", "Bulgarian Split Squats", "Hack Squats", "Walking Lunges"],
        "Legs (Hamstrings)": ["Romanian Deadlifts", "Lying Leg Curls", "Stiff-Leg Deadlifts", "Good Mornings", "Nordic Curls", "Seated Leg Curls"],
        "Glutes": ["Hip Thrusts", "Bulgarian Split Squats", "Glute Bridge", "Cable Kickbacks", "Step-Ups", "Sumo Deadlifts"],
        "Abs/Core": ["Crunches", "Plank", "Hanging Leg Raises", "Cable Woodchops", "Russian Twists", "Ab Wheel Rollouts"],
        "Calves": ["Standing Calf Raises", "Seated Calf Raises", "Donkey Calf Raises", "Smith Machine Calf Raises", "Leg Press Calf Raises"],
    }
    db = database.SessionLocal()
    try:
        count = db.query(models.ExerciseLibrary).count()
        if count > 0:
            logging.info(f"📦 Exercise library already seeded ({count} exercises)")
            return
        added = 0
        for muscle_group, exercises in SEED_EXERCISES.items():
            for name in exercises:
                nl = name.lower().strip()
                exists = db.query(models.ExerciseLibrary).filter_by(name_lower=nl).first()
                if not exists:
                    try:
                        db.add(models.ExerciseLibrary(
                            name=name, name_lower=nl,
                            muscle_group=muscle_group, source="fallback"
                        ))
                        db.commit()
                        added += 1
                    except Exception:
                        db.rollback()  # Skip duplicate
        logging.info(f"🌱 Seeded exercise library with {added} exercises")
    except Exception as e:
        logging.warning(f"Seed error (non-fatal): {e}")
        db.rollback()
    finally:
        db.close()

_seed_exercise_library()

app = FastAPI()

from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

@app.exception_handler(RequestValidationError)
async def validation_exception_handler(request, exc):
    body = await request.body()
    with open("422_error_log.txt", "a", encoding="utf-8") as f:
        f.write(f"422 Validation Error: {exc.errors()}\n")
        f.write(f"Raw body: {body.decode('utf-8')}\n\n")
    logging.error(f"422 Validation Error: {exc.errors()}")
    logging.error(f"Raw body: {body.decode('utf-8')}")
    return JSONResponse(
        status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
        content={"detail": exc.errors(), "body": body.decode('utf-8')}
    )

@app.get("/")
def read_root():
    return {"status": "FitPal AI Backend is running", "frontend": "http://localhost:5173", "timestamp": datetime.datetime.now(UTC)}

@app.get("/favicon.ico")
def favicon():
    from fastapi.responses import FileResponse
    favicon_path = os.path.join("..", "public", "favicon.svg")
    if os.path.exists(favicon_path):
        return FileResponse(favicon_path)
    return {"message": "No favicon found"}

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)

# ===== AI-KLIENT INITIALISERING =====
# Prioritet: Groq (sky, rask) → Gemini (sky, fallback)

# 1. Groq (sky, gratis, RASK — primær sky-AI) — supports multiple API keys for rotation
groq_clients = []
for env_key in ["GROQ_API_KEY", "GROQ_API_KEY_2"]:
    key = os.getenv(env_key)
    if key and key not in ("din_groq_nøkkel_her", "din_andre_groq_nøkkel_her"):
        groq_clients.append(OpenAI(api_key=key, base_url="https://api.groq.com/openai/v1"))
        logging.info(f"✅ Groq klient initialisert ({env_key})")

groq_client = groq_clients[0] if groq_clients else None  # backward compatibility
if not groq_clients:
    logging.warning("⚠️ Groq API-nøkkel mangler. Sets GROQ_API_KEY i backend/.env")

# Groq model fallback chain (each model has separate rate limits)
GROQ_MODELS = [
    "llama-3.3-70b-versatile",        # Best quality, 100K tokens/day
    "qwen/qwen3-32b",                 # Great quality, 500K tokens/day
    "meta-llama/llama-4-scout-17b-16e-instruct",  # Good quality, 500K tokens/day
    "llama-3.1-8b-instant",           # OK quality, 500K tokens/day
]

# 2. Gemini (sky, fallback)
api_key = os.getenv("GEMINI_API_KEY")
client = genai.Client(api_key=api_key) if api_key else None
if client:
    logging.info("✅ Gemini fallback-klient initialisert")

# 3. Eksterne APIer (100% gratis, ingen nøkler nødvendig!)
logging.info("✅ Lokal næringsverdi-DB aktiv (makro-estimering, ~100 matvarer)")
logging.info("✅ TheMealDB API aktiv (måltidssuggestions, ingen nøkkel nødvendig)")
logging.info("✅ WGER API aktiv (øvelsessuggestions, ingen nøkkel nødvendig)")


# ===== ACTIVITY-FACTOR MAPPING =====
ACTIVITY_FACTORS = {
    "Sedentary": 1.2,
    "Lightly active": 1.375,
    "Moderately active": 1.55,
    "Very active": 1.725,
    "Extremely active": 1.9,
}

def get_activity_factor(activity_level: str) -> float:
    """Maps a user-friendly activity level string to the Mifflin-St Jeor multiplier."""
    if not activity_level:
        return 1.55
    if activity_level in ACTIVITY_FACTORS:
        return ACTIVITY_FACTORS[activity_level]
    low = activity_level.lower()
    if "sedentary" in low or "lite aktiv" in low or "stillesittende" in low:
        return 1.2
    if "light" in low or "lett aktiv" in low:
        return 1.375
    if "very" in low or "veldig" in low or "hard" in low:
        return 1.725
    if "extreme" in low or "ekstrem" in low or "intense" in low:
        return 1.9
    return 1.55


# ===== LOKAL MAKRO-KALKULATOR (ingen AI nødvendig) =====
def calculate_daily_targets(gender: str, age: float, weight: float, height: float, goal: str, activity_factor: float = 1.55, progress_diff: float = 0.0, cardio: str = "None") -> dict:
    """Mifflin-St Jeor BMR → TDEE → Justert for mål + platåkorreksjon + cardio. Ren matematikk."""
    if gender.lower() in ('mann', 'male', 'm'):
        bmr = 10 * weight + 6.25 * height - 5 * age + 5
    else:
        bmr = 10 * weight + 6.25 * height - 5 * age - 161
    
    tdee = bmr * activity_factor
    
    g = goal.lower()
    is_endurance = 'endurance' in g or 'stamina' in g or 'cardio' in g
    
    if 'loss' in g or 'cut' in g or 'tap' in g:
        target_kcal = tdee - 500
        if progress_diff > 0.5:
            target_kcal -= 150
        elif progress_diff < -0.5:
            target_kcal += 150
    elif 'gain' in g or 'muscle' in g or 'bulk' in g or 'bygg' in g or 'muskel' in g:
        target_kcal = tdee + 300
    elif is_endurance:
        target_kcal = tdee + 200  # Slight surplus to fuel cardio
    else:
        target_kcal = tdee
    
    # Extra calories for heavy cardio to compensate for burn
    if cardio in ("Moderate", "Heavy"):
        target_kcal += 100
    
    target_kcal = round(max(target_kcal, 1400))
    
    if is_endurance:
        # Endurance macros: higher carbs for glycogen, adequate protein
        protein = round(weight * 1.6)
        fat = round(weight * 0.8)
        carbs = round((target_kcal - (protein * 4 + fat * 9)) / 4)
    else:
        protein = round(weight * 2.0)
        fat = round(weight * 0.8)
        carbs = round((target_kcal - (protein * 4 + fat * 9)) / 4)
    
    carbs = max(carbs, 50)
    
    return {"calories": target_kcal, "protein": protein, "carbs": carbs, "fat": fat}


def recommend_weight_timeframe(weight, target_weight):
    """Compute a safe, evidence-based timeframe for the user's weight goal.

    Loss: 0.5-1.0 kg/week is the standard sustainable range (ideal ~0.75).
    Gain: 0.25-0.5 kg/week is the standard lean-gain range (ideal ~0.35).
    Returns None when weight or target_weight is missing/invalid.
    """
    try:
        w = float(weight)
        tw = float(target_weight)
    except (TypeError, ValueError):
        return None
    if w <= 0 or tw <= 0:
        return None

    diff = tw - w
    if diff < 0:
        kg = abs(diff)
        return {
            "kind": "loss",
            "kg_to_change": round(kg, 1),
            "recommended_weeks": max(round(kg / 0.75), 4),
            "min_weeks": max(round(kg / 1.0), 4),
            "max_weeks": round(kg / 0.5),
            "rate_low": 0.5,
            "rate_high": 1.0,
            "rate_ideal": 0.75,
            "reasoning": "0.5-1.0 kg/week is the evidence-based safe range for sustainable fat loss without major muscle loss.",
        }
    if diff > 0:
        kg = diff
        return {
            "kind": "gain",
            "kg_to_change": round(kg, 1),
            "recommended_weeks": max(round(kg / 0.35), 4),
            "min_weeks": max(round(kg / 0.5), 4),
            "max_weeks": round(kg / 0.25),
            "rate_low": 0.25,
            "rate_high": 0.5,
            "rate_ideal": 0.35,
            "reasoning": "0.25-0.5 kg/week is the evidence-based range for adding lean muscle without excess fat gain.",
        }
    return {
        "kind": "maintain",
        "kg_to_change": 0,
        "recommended_weeks": 12,
        "min_weeks": 8,
        "max_weeks": 16,
        "reasoning": "Already at goal weight — recommend ~12 weeks for a recomposition / habit-building cycle.",
    }


# ===== SMART AI-KALL (Groq → Gemini) =====
async def smart_ai_call(system_prompt: str, user_prompt: str, temperature: float = 0.7, json_mode: bool = True, max_output_tokens: int = 8192) -> str:
    """Prøver AI-leverandører i rekkefølge: Groq (rask) → Gemini (fallback).
    Returnerer rå tekst-respons. max_output_tokens hever Gemini-grensen for store svar."""
    import time
    errors = []
    
    # 1. Groq (sky, rask, sjenerøse kvoter)
    if groq_client:
        for groq_model in ["llama-3.3-70b-versatile", "llama-3.1-8b-instant"]:
            try:
                logging.info(f"⚡ Prøver Groq ({groq_model})...")
                def call_groq(m=groq_model):
                    kwargs = {
                        "model": m,
                        "messages": [
                            {"role": "system", "content": system_prompt},
                            {"role": "user", "content": user_prompt}
                        ],
                        "temperature": temperature,
                        "max_tokens": 4096,
                    }
                    if json_mode:
                        kwargs["response_format"] = {"type": "json_object"}
                    return groq_client.chat.completions.create(**kwargs)
                response = await asyncio.to_thread(call_groq)
                result = response.choices[0].message.content
                logging.info(f"✅ Groq ({groq_model}) svarte OK")
                return result
            except Exception as e:
                errors.append(f"Groq({groq_model}): {str(e)[:100]}")
                logging.warning(f"Groq {groq_model} failed: {str(e)[:100]}")
                time.sleep(0.5)
    
    # 3. Gemini (sky, fallback)
    if client:
        for model_name in GEMINI_MODELS:
            try:
                logging.info(f"🌐 Prøver Gemini ({model_name})...")
                def call_gemini(m=model_name):
                    config_kwargs = {
                        "system_instruction": system_prompt,
                        "temperature": temperature,
                        "max_output_tokens": max_output_tokens,
                    }
                    if json_mode:
                        config_kwargs["response_mime_type"] = "application/json"
                    return client.models.generate_content(
                        model=m,
                        contents=user_prompt,
                        config=types.GenerateContentConfig(**config_kwargs)
                    )
                response = await asyncio.to_thread(call_gemini)
                logging.info(f"✅ Gemini ({model_name}) svarte OK")
                return response.text
            except Exception as e:
                errors.append(f"Gemini({model_name}): {str(e)[:100]}")
                logging.warning(f"Gemini {model_name} failed: {str(e)[:100]}")
                time.sleep(1.0)
    
    error_summary = " | ".join(errors)
    raise Exception(f"Alle AI-leverandører failed: {error_summary}")


# ===== PLAN-CACHING =====
PLAN_CACHE_TTL_HOURS = 24

def get_profile_hash(data: dict) -> str:
    """Lager en unik hash av profildataene for cache-oppslag."""
    key_fields = ['gender', 'age', 'weight', 'targetWeight', 'height', 'diet', 'allergies', 'goal', 'days', 'level', 'split']
    cache_str = "|".join(str(data.get(f, '')) for f in key_fields)
    return hashlib.sha256(cache_str.encode()).hexdigest()[:16]

def get_cached_plan(db: Session, profile_hash: str, plan_type: str):
    """Sjekker om det finnes en cached plan som er under TTL."""
    cutoff = datetime.datetime.utcnow() - datetime.timedelta(hours=PLAN_CACHE_TTL_HOURS)
    cached = db.query(models.PlanCache).filter(
        models.PlanCache.profile_hash == profile_hash,
        models.PlanCache.plan_type == plan_type,
        models.PlanCache.created_at > cutoff
    ).order_by(models.PlanCache.created_at.desc()).first()
    if cached:
        return json.loads(cached.plan_data)
    return None

def save_plan_cache(db: Session, profile_hash: str, plan_type: str, plan_data: dict):
    """Lagrer en generert plan i cache."""
    new_cache = models.PlanCache(
        profile_hash=profile_hash,
        plan_type=plan_type,
        plan_data=json.dumps(plan_data, ensure_ascii=False)
    )
    db.add(new_cache)
    db.commit()


# ===== SYSTEM PROMPTS (V4 — AI gjør KUN diett, trening bygges lokalt) =====

SYSTEM_PROMPT_DIET_ONLY = """Du er "FitPal AI", en vitenskapsbasert ernæringsfysiolog.
OPPGAVE: Generer EN KOMPLETT 7-DAGERS KOSTHOLDSPLAN. Du trenger IKKE lage treningsprogram — det er allerede ferdig.

KRITISK: Du MÅ inkludere EKSAKT 7 dager: Mandag, Tirsdag, Onsdag, Torsdag, Fredag, Lørdag, Søndag.

REGLER:
- Du FÅR ferdigberegnede daily_targets. BRUK DEM.
- 4 måltider per dag: Frokost, Lunsj, Middag, Kveldsmat.
- Summen per dag MÅ matche daily_targets (maks +/- 50 kcal).
- Fordeling: Frokost 20%, Lunsj 30%, Middag 35%, Kveldsmat 15%.
- Hvert måltid: "prep" felt med tilberedning (1-2 setninger).
- Ingredienser MÅ ha: name, amount, calories, protein, carbs, fat.
- Minst 3 ulike frokoster, 5 ulike middager i uken.
- Gjenbruk råvarer i ULIKE retter.
- Inkluder fruit og vegetables daglig.
- Bruk gjerne noen av de FORESLÅTTE OPPSKRIFTENE nedenfor som inspirasjon.

KOMPAKT JSON:
{"daily_targets":{...},"days":[{"name":"Monday","meals":[{"type":"Breakfast","name":"...","prep":"...","macros":{"calories":400,"protein":20,"carbs":50,"fat":10},"ingredients":[{"name":"...","amount":"80g","calories":300,"protein":10,"carbs":50,"fat":5}]}]}]}
"""

SYSTEM_PROMPT_WORKOUT = """
Du er "FitPal AI", en vitenskapsbasert personlig trener.
Mål: Generer ET 7-DAGERS TRENINGSPROGRAM (Mandag-Søndag).

REGLER:
1. Gi sets og reps for alle øvelser.
2. Legg inn hviledager med tom exercises-liste.
3. KOMPAKT JSON.

JSON FORMAT:
{"explanation":"...","days":[{"name":"Monday","workout":"Push","exercises":[{"name":"Benkpress","sets":4,"reps":"8-10"}]}]}
"""


# ===== LOKAL TRENINGSPROGRAM-BYGGER (WGER, ingen AI!) =====

SPLIT_CONFIGS = {
    "Push/Pull/Legs": {
        "Push": ["Chest", "Shoulders", "Triceps"],
        "Pull": ["Back", "Biceps"],
        "Legs": ["Legs (Quadriceps)", "Legs (Hamstrings)", "Calves"],
    },
    "Upper/Lower": {
        "Upper body": ["Chest", "Back", "Shoulders", "Biceps", "Triceps"],
        "Lower body": ["Legs (Quadriceps)", "Legs (Hamstrings)", "Glutes", "Calves"],
    },
    "Full body": {
        "Full body": ["Chest", "Back", "Shoulders", "Legs (Quadriceps)", "Abs/Core"],
    },
    "Bro split": {
        "Chest": ["Chest"],
        "Back": ["Back"],
        "Shoulders & Arms": ["Shoulders", "Biceps", "Triceps"],
        "Legs": ["Legs (Quadriceps)", "Legs (Hamstrings)", "Calves"],
    },
}

def normalize_split(split: str) -> str:
    if not split: return "Push/Pull/Legs"
    s = split.lower().replace(" ", "").replace("-", "")
    if "bro" in s or "isol" in s:
        return "Bro split"
    if "full" in s:
        return "Full body"
    if "upper" in s or "lower" in s or "over" in s or "under" in s:
        return "Upper/Lower"
    return "Push/Pull/Legs"

def get_training_schedule(split: str, days_per_week: int):
    """Returnerer en 7-dagers treningsplan basert på splitt og antall dager."""
    ALL_DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
    
    clean_split = normalize_split(split)
    config = SPLIT_CONFIGS.get(clean_split, SPLIT_CONFIGS["Push/Pull/Legs"])
    workout_names = list(config.keys())
    
    # Definer treningsdager basert på antall dager per uke
    if days_per_week <= 2:
        training_indices = [0, 3]  # Man, Tor
    elif days_per_week == 3:
        training_indices = [0, 2, 4]  # Man, Ons, Fre
    elif days_per_week == 4:
        training_indices = [0, 1, 3, 4]  # Man, Tir, Tor, Fre
    elif days_per_week == 5:
        training_indices = [0, 1, 2, 3, 4]  # Man-Fre
    elif days_per_week >= 6:
        training_indices = [0, 1, 2, 3, 4, 5]  # Man-Lør
    else:
        training_indices = [0, 2, 4]
    
    schedule = []
    workout_idx = 0
    
    for i in range(7):
        if i in training_indices:
            workout_label = workout_names[workout_idx % len(workout_names)]
            muscle_groups = config[workout_label]
            schedule.append((ALL_DAYS[i], workout_label, muscle_groups))
            workout_idx += 1
        else:
            schedule.append((ALL_DAYS[i], None, None))
    
    return schedule

async def build_workout_locally(split: str, days_per_week: int, level: str, schedule_override=None, cardio: str = "None", goal: str = "Muscle gain") -> dict:
    """Bygger komplett 7-dagers treningsprogram med WGER-øvelser + cardio. Ingen AI, med mindre schedule_override er gitt."""
    import random
    
    try:
        days_int = int(days_per_week)
    except (ValueError, TypeError):
        days_int = 4
    
    # Resolve cardio level: use explicit value or smart default from goal
    if cardio == "None" or not cardio:
        cardio = CARDIO_DEFAULTS.get(goal, "None")
    
    cardio_sessions_target = CARDIO_SESSIONS.get(cardio, 0)
    cardio_duration = CARDIO_DURATION.get(cardio, {}).get(level or "Intermediate", 30)
    cardio_pool = CARDIO_EXERCISES.get(cardio, [])
    
    schedule = schedule_override if schedule_override else get_training_schedule(split, days_int)
    
    days = []
    used_exercises = []  # Unngå duplikater på tvers av dager
    cardio_added = 0
    rest_day_indices = []
    
    for idx, (day_name, workout_label, muscle_groups) in enumerate(schedule):
        if workout_label is None:
            rest_day_indices.append(idx)
            days.append({
                "name": day_name,
                "workout": "Rest day",
                "exercises": []
            })
        else:
            exercises = []
            target_workout_exercises = 6
            num_ex_per_mg = max(2, target_workout_exercises // max(1, len(muscle_groups)))
            
            for mg in muscle_groups:
                # Priority 1: Local DB (instant, never fails)
                db = database.SessionLocal()
                try:
                    local_exs = get_exercises_from_local_db(
                        db, muscle_group=mg, num=num_ex_per_mg,
                        exclude=used_exercises, level=level or "Intermediate"
                    )
                    if len(local_exs) >= num_ex_per_mg:
                        logging.info(f"📦 Using {len(local_exs)} exercises from local DB for {mg}")
                        for ex in local_exs[:num_ex_per_mg]:
                            exercises.append(ex)
                            used_exercises.append(ex["name"])
                        db.close()
                        # Also try WGER in background to discover new exercises (non-blocking)
                        try:
                            await get_exercises_from_wger(
                                muscle_group=mg, num=num_ex_per_mg,
                                exclude=used_exercises, level=level or "Intermediate"
                            )
                        except Exception:
                            pass
                        continue
                except Exception:
                    pass
                finally:
                    db.close()

                # Priority 2: WGER API (slower, but discovers new exercises → saved to DB)
                try:
                    exs = await get_exercises_from_wger(
                        muscle_group=mg, num=num_ex_per_mg,
                        exclude=used_exercises, level=level or "Intermediate"
                    )
                    for ex in exs:
                        exercises.append(ex)
                        used_exercises.append(ex["name"])
                except Exception as e:
                    logging.warning(f"WGER failed for {mg}: {e}")
                    # Priority 3: Hardcoded fallback (last resort)
                    defaults = LEVEL_DEFAULTS.get(level, LEVEL_DEFAULTS["Intermediate"])
                    FALLBACK_EXERCISES = {
                        "Chest": ["Bench Press", "Incline Dumbbell Press", "Cable Flyes", "Push-Ups", "Dumbbell Chest Press", "Chest Dips"],
                        "Back": ["Pull-Ups", "Barbell Rows", "Lat Pulldown", "Seated Cable Row", "Dumbbell Rows", "Face Pulls"],
                        "Shoulders": ["Overhead Press", "Lateral Raises", "Front Raises", "Reverse Flyes", "Arnold Press", "Upright Rows"],
                        "Biceps": ["Barbell Curls", "Hammer Curls", "Concentration Curls", "Cable Curls", "Incline Dumbbell Curls"],
                        "Triceps": ["Tricep Pushdowns", "Overhead Tricep Extension", "Skull Crushers", "Close-Grip Bench Press", "Dips"],
                        "Legs": ["Squats", "Leg Press", "Romanian Deadlifts", "Leg Curls", "Calf Raises", "Lunges"],
                        "Abs": ["Crunches", "Plank", "Hanging Leg Raises", "Cable Woodchops", "Russian Twists"],
                        "Glutes": ["Hip Thrusts", "Bulgarian Split Squats", "Glute Bridge", "Cable Kickbacks", "Step-Ups"],
                    }
                    fallback_list = FALLBACK_EXERCISES.get(mg, [f"{mg} Exercise 1", f"{mg} Exercise 2", f"{mg} Exercise 3"])
                    for ex_name in fallback_list[:num_ex_per_mg]:
                        if ex_name not in used_exercises:
                            exercises.append({
                                "name": ex_name,
                                "sets": defaults["sets"],
                                "reps": defaults["reps"]
                            })
                            used_exercises.append(ex_name)
            
            display_workout = workout_label
            if muscle_groups and len(muscle_groups) > 0:
                mg_joined = ", ".join(muscle_groups)
                # Bare legg til parentes med muskelgrupper hvis navnet ikke allerede er muskelgruppen
                if workout_label not in muscle_groups:
                    display_workout = f"{workout_label} ({mg_joined})"
            
            days.append({
                "name": day_name,
                "workout": display_workout,
                "exercises": exercises
            })
    
    # Add cardio ONLY on training days (post-workout) — never on rest days
    if cardio_sessions_target > 0 and cardio_pool:
        training_days = [day for day in days if day["workout"] != "Rest day" and day["exercises"]]
        # Spread cardio evenly across training days
        for i, day in enumerate(training_days):
            if cardio_added >= cardio_sessions_target:
                break
            chosen = random.choice(cardio_pool)
            short_duration = max(15, cardio_duration - 10)  # Shorter after weights
            day["exercises"].append({
                "name": f"{chosen['icon']} {chosen['name']} (post-workout)",
                "sets": 1,
                "reps": f"{short_duration} min",
                "is_cardio": True
            })
            cardio_added += 1
    
    cardio_note = f" + {cardio} cardio ({cardio_added}x/week)" if cardio_added > 0 else ""
    return {
        "explanation": f"{split} split, {days_int} days/week, {level} level{cardio_note}. Exercises sourced from WGER exercise database.",
        "days": days
    }


# ===== PRE-FETCH OPPSKRIFTER FRA TheMealDB (for AI-inspirasjon) =====

async def prefetch_recipe_names(num: int = 15) -> list:
    """Henter tilfeldige oppskriftsnavn fra TheMealDB for AI-inspirasjon."""
    import random
    categories = ["Chicken", "Beef", "Seafood", "Pasta", "Vegetarian", "Breakfast", "Side"]
    recipes = []
    
    try:
        async with httpx.AsyncClient(timeout=8) as http:
            # Hent fra 3 tilfeldige kategorier
            selected = random.sample(categories, min(3, len(categories)))
            for cat in selected:
                try:
                    resp = await http.get(
                        "https://www.themealdb.com/api/json/v1/1/filter.php",
                        params={"c": cat}
                    )
                    if resp.status_code == 200:
                        meals = resp.json().get("meals", [])
                        random.shuffle(meals)
                        for m in meals[:5]:
                            recipes.append(m.get("strMeal", ""))
                except Exception:
                    continue
    except Exception as e:
        logging.warning(f"TheMealDB prefetch failed: {e}")
    
    random.shuffle(recipes)
    return recipes[:num]


# ===== INGREDIENS-BYGGER: Skalerer ingredienser til makromål =====

# Realistiske porsjonsgrenser for 1 person (min, maks) i gram
# Min = under dette er mengden meningsløs, dropp ingrediensen
PORTION_LIMITS = {
    "protein": (80, 250),    # Kjøtt, fisk — minst 80g for en porsjon
    "egg": (50, 250),        # Egg — minst 1 egg (50g)
    "dairy": (50, 350),      # Yogurt, cottage cheese, skyr
    "carb": (30, 150),       # Rice, pasta, oats — 30g min, 150g maks
    "bread": (30, 160),      # Brød
    "potato": (80, 350),     # Potet
    "cold cuts": (20, 80),   # Skinke, salami
    "vegetable": (30, 200),  # Grønnsak
    "fruit": (30, 200),      # Frukt/bær
    "milk": (50, 400),       # Melk — minst 0.5 dl
    "fat": (3, 30),          # Olje, smør — minst 3g
    "protein powder": (15, 45), # Proteinpulver — minst halv scoop
    "other": (10, 30),       # Nøtter, topping-ost — maks 30g
    "skip": (0, 0),          # Spices/salt — fjernes
}

def _classify_ingredient(name: str) -> str:
    """Klassifiserer en ingrediens for å finne riktig porsjonsgrense."""
    n = name.lower()
    proteins = {"chicken", "chicken breast", "chicken thigh", "beef", "salmon", "cod", 
                "tuna", "ground beef", "kalkun", "shrimp", "mackerel", "tofu", "pork"}
    palegg = {"ham", "salami", "serrano ham", "chicken cold cuts"}
    carbs = {"rice", "pasta", "oats", "quinoa", "tortilla", "crispbread"}
    potatoes = {"potato", "potatoes", "sweet potato"}
    vegs = {"spinach", "broccoli", "tomato", "bell pepper", "carrot", "cucumber", "onion", "mushroom", "corn", "peas"}
    fruits = {"banana", "apple", "blueberries", "strawberries", "raspberries", "orange", "mango"}
    dairy = {"yogurt", "greek yogurt", "cottage cheese", "skyr", "cream cheese"}
    topping_cheese = {"parmesan", "mozzarella", "feta", "cheddar", "cheese"}
    nuts = {"almonds", "walnuts", "peanuts", "cashews", "almonds / walnuts", "peanut butter", "mixed nuts"}
    
    if n in proteins: return "protein"
    if n in palegg: return "cold cuts"
    if n == "egg": return "egg"
    if n in topping_cheese: return "other"  # Topping-ost: 10-50g
    if n in dairy: return "dairy"
    if n in nuts: return "other"             # Nøtter: 10-50g
    if n in carbs: return "carb"
    if n in potatoes: return "potato"
    if n == "bread": return "bread"
    if n in vegs: return "vegetable"
    if n in fruits: return "fruit"
    if n == "milk": return "milk"
    if n in {"olive oil", "butter", "oil", "avocado"}: return "fat"
    if "protein powder" in n or "proteinpulver" in n or "whey" in n: return "protein powder"
    # Spices og småting som ikke skal være med
    skip_words = {"salt", "pepper", "spices", "garlic", "ginger", "cinnamon", 
                  "oregano", "basil", "thyme", "paprika spice", "chili",
                  "soy sauce", "vinegar", "lemon juice", "honey", "sugar",
                  "taco spice", "curry", "turmeric", "nutmeg",
                  "fiber", "water", "is"}
    if n in skip_words: return "skip"
    # Fuzzy match
    for p in proteins:
        if p in n or n in p: return "protein"
    for v in vegs:
        if v in n or n in v: return "vegetable"
    for f in fruits:
        if f in n or n in f: return "fruit"
    for d in dairy:
        if d in n or n in d: return "dairy"
    return "other"

def build_ingredients_for_meal(template: dict, target_macros: dict) -> list:
    """Bygger ingrediensliste med eksakte gram-mengder slik at makromålene treffes algebraisk.
    Løser: Protein → Karbo → Fett sekvensielt, subtraherer kryss-bidrag underveis."""
    import random as _rng

    GENERIC_REPLACEMENTS = {
        "fruit": ["apple", "banana", "orange"],
        "fruit pieces": ["apple", "banana", "orange"],
        "fruit mix": ["apple", "banana"],
        "greens": ["spinach", "broccoli", "carrot"],
        "vegetables": ["spinach", "broccoli", "bell pepper"],
        "vegetable mix": ["broccoli", "carrot", "bell pepper"],
        "berries": ["blueberries", "strawberries", "raspberries"],
        "berry mix": ["blueberries", "strawberries", "raspberries"],
        "wild berries": ["blueberries", "raspberries"],
        "salad": ["spinach", "cucumber", "tomato"],
        "leafy greens": ["spinach"],
        "salad mix": ["spinach", "tomato", "cucumber"],
    }

    # --- Parse ingredients ---
    PRO_CATS = {"protein", "egg", "dairy", "protein powder", "cold cuts"}
    CARB_CATS = {"carb", "bread", "potato"}
    FAT_CATS = {"fat"}
    OTHER_CATS = {"vegetable", "fruit", "milk", "other"}

    items = []
    for ing_name, base_grams in template["ingredients"]:
        lower_name = ing_name.lower()
        if lower_name in GENERIC_REPLACEMENTS:
            clean_name = _rng.choice(GENERIC_REPLACEMENTS[lower_name])
        else:
            clean_name = ing_name

        macros = NUTRITION_DB.get(clean_name)
        if not macros:
            for db_key, db_macros in NUTRITION_DB.items():
                if db_key in clean_name or clean_name in db_key:
                    macros = db_macros
                    break
        if not macros:
            macros = {"calories": 50, "protein": 3, "carbs": 5, "fat": 2}

        cat = _classify_ingredient(clean_name)
        limits = PORTION_LIMITS.get(cat, PORTION_LIMITS["other"])
        max_g = limits[1]
        if cat in ["protein", "carb", "potato"]:
            max_g = max(max_g, 350)

        items.append({
            "name": clean_name.capitalize(),
            "cal100": macros["calories"], "pro100": macros["protein"],
            "carb100": macros["carbs"], "fat100": macros["fat"],
            "cat": cat, "min_g": limits[0], "max_g": max_g,
            "base_g": base_grams, "grams": 0.0
        })

    # --- Inject Whey for oat-based meals without protein ---
    has_oats = any("oat" in i["name"].lower() or "havre" in i["name"].lower() for i in items)
    has_whey = any("whey" in i["name"].lower() or "protein powder" in i["name"].lower() for i in items)
    if has_oats and not has_whey:
        m = NUTRITION_DB.get("whey protein powder", {"calories": 380, "protein": 80, "carbs": 5, "fat": 3})
        items.append({
            "name": "Whey Protein Powder",
            "cal100": m["calories"], "pro100": m["protein"],
            "carb100": m["carbs"], "fat100": m["fat"],
            "cat": "protein powder", "min_g": 0, "max_g": 60,
            "base_g": 30, "grams": 0.0
        })

    # --- Classify items by role ---
    pro_items = sorted([i for i in items if i["cat"] in PRO_CATS], key=lambda x: x["pro100"], reverse=True)
    carb_items = sorted([i for i in items if i["cat"] in CARB_CATS], key=lambda x: x["carb100"], reverse=True)
    fat_items = [i for i in items if i["cat"] in FAT_CATS]
    other_items = [i for i in items if i["cat"] in OTHER_CATS]
    skip_items = [i for i in items if i["cat"] == "skip"]

    # --- Step 1: Fix "neutral" items (vegs, fruit, milk) at template amounts ---
    for item in other_items:
        item["grams"] = max(item["min_g"], min(item["max_g"], item["base_g"]))
    for item in skip_items:
        item["grams"] = 0

    # Calculate macro contributions from fixed items
    fixed_pro = sum(i["grams"] / 100 * i["pro100"] for i in other_items)
    fixed_carb = sum(i["grams"] / 100 * i["carb100"] for i in other_items)
    fixed_fat = sum(i["grams"] / 100 * i["fat100"] for i in other_items)

    remaining_pro = target_macros["protein"] - fixed_pro
    remaining_carb = target_macros["carbs"] - fixed_carb
    remaining_fat = target_macros["fat"] - fixed_fat

    # --- Step 2: Solve protein sources → exact grams to hit protein target ---
    # Also cap protein grams if the fat side-effect would overshoot fat budget
    for item in pro_items:
        if remaining_pro <= 0 or item["pro100"] < 1:
            item["grams"] = 0
            continue
        needed_g = (remaining_pro / item["pro100"]) * 100
        # Cap: if this protein source is fat-heavy (salmon=13g fat/100g), 
        # don't let its fat contribution exceed remaining fat budget
        if item["fat100"] > 5 and remaining_fat > 0:
            max_g_for_fat = (remaining_fat / item["fat100"]) * 100
            needed_g = min(needed_g, max_g_for_fat)
        item["grams"] = max(item["min_g"], min(item["max_g"], round(needed_g)))
        remaining_pro -= item["grams"] / 100 * item["pro100"]
        remaining_carb -= item["grams"] / 100 * item["carb100"]
        remaining_fat -= item["grams"] / 100 * item["fat100"]

    # --- Step 2.5: If protein still short (fat-heavy source was capped), add lean whey ---
    # ONLY for oat/porridge/dairy meals — NOT for egg/meat meals (whey in omelette = nonsense)
    has_eggs = any(i["cat"] == "egg" for i in items)
    has_meat = any(i["cat"] in {"protein", "cold cuts"} for i in items)
    whey_appropriate = has_oats or any("skyr" in i["name"].lower() or "cottage" in i["name"].lower() or "yogurt" in i["name"].lower() for i in items)
    
    if remaining_pro > 3 and whey_appropriate and not has_eggs:
        whey_exists = any(i["name"].lower() == "whey protein powder" for i in items)
        if not whey_exists:
            m = NUTRITION_DB.get("whey protein powder", {"calories": 380, "protein": 80, "carbs": 5, "fat": 3})
            whey = {
                "name": "Whey Protein Powder", "cal100": m["calories"], "pro100": m["protein"],
                "carb100": m["carbs"], "fat100": m["fat"],
                "cat": "protein powder", "min_g": 0, "max_g": 60,
                "base_g": 30, "grams": 0.0
            }
            needed_g = (remaining_pro / whey["pro100"]) * 100
            whey["grams"] = max(0, min(whey["max_g"], round(needed_g)))
            remaining_pro -= whey["grams"] / 100 * whey["pro100"]
            remaining_carb -= whey["grams"] / 100 * whey["carb100"]
            remaining_fat -= whey["grams"] / 100 * whey["fat100"]
            items.append(whey)

    # --- Step 3: Solve carb sources → exact grams to hit remaining carb target ---
    for item in carb_items:
        if remaining_carb <= 0 or item["carb100"] < 1:
            item["grams"] = 0
            continue
        needed_g = (remaining_carb / item["carb100"]) * 100
        item["grams"] = max(item["min_g"], min(item["max_g"], round(needed_g)))
        remaining_carb -= item["grams"] / 100 * item["carb100"]
        remaining_fat -= item["grams"] / 100 * item["fat100"]

    # --- Step 3.5: If carb gap is still large and no carb items, scale up fruit ---
    if remaining_carb > 5 and not carb_items:
        fruit_items = sorted([i for i in other_items if i["carb100"] > 10], 
                            key=lambda x: x["carb100"], reverse=True)
        for item in fruit_items:
            if remaining_carb <= 0:
                break
            extra_g = (remaining_carb / item["carb100"]) * 100
            new_grams = min(item["max_g"], round(item["grams"] + extra_g))
            added = new_grams - item["grams"]
            if added > 0:
                item["grams"] = new_grams
                remaining_carb -= added / 100 * item["carb100"]
                remaining_fat -= added / 100 * item["fat100"]

    # --- Step 4: Solve fat sources → exact grams to hit remaining fat target ---
    if remaining_fat > 1:
        if not fat_items:
            has_bread = any(i["cat"] in {"bread"} for i in items)
            has_salad = any(n in i["name"].lower() for i in items for n in ["salad", "spinach", "lettuce", "leafy"])
            has_pasta = any(w in i["name"].lower() for i in items for w in ["pasta", "spaghetti", "penne", "lasagna", "macaroni", "fusilli"])
            if has_oats or any(w in i["name"].lower() for i in items for w in ["skyr", "cottage", "yogurt", "yoghurt", "kvarg"]):
                fd = {"name": "Almonds / Walnuts", "cal": 600, "pro": 21, "carb": 21, "fat": 50, "max": 40}
            elif has_pasta:
                fd = {"name": "Parmesan", "cal": 431, "pro": 38, "carb": 4, "fat": 29, "max": 40}
            else:
                fd = {"name": "Avocado", "cal": 160, "pro": 2, "carb": 9, "fat": 15, "max": 100}
            new_item = {
                "name": fd["name"], "cal100": fd["cal"], "pro100": fd["pro"],
                "carb100": fd["carb"], "fat100": fd["fat"],
                "cat": "fat", "min_g": 0, "max_g": fd["max"],
                "base_g": 10, "grams": 0.0
            }
            items.append(new_item)
            fat_items.append(new_item)

        for item in fat_items:
            if remaining_fat <= 0 or item["fat100"] < 1:
                item["grams"] = 0
                continue
            needed_g = (remaining_fat / item["fat100"]) * 100
            item["grams"] = max(item["min_g"], min(item["max_g"], round(needed_g)))
            remaining_fat -= item["grams"] / 100 * item["fat100"]
    else:
        for item in fat_items:
            item["grams"] = 0

    # --- Step 5: CORRECTION PASS ---
    # Carb sources (oats=13g pro/100g) and fat sources (almonds=21g pro/100g) 
    # contribute extra protein. Reduce the protein sources to compensate.
    all_active = [i for i in items if i["grams"] > 0 and i["cat"] != "skip"]
    actual_pro = sum(i["grams"] / 100 * i["pro100"] for i in all_active)
    pro_excess = actual_pro - target_macros["protein"]
    
    if pro_excess > 1:
        for item in sorted(pro_items, key=lambda x: x["pro100"], reverse=True):
            if item["grams"] <= item["min_g"] or pro_excess <= 0.5:
                break
            reduce_g = (pro_excess / item["pro100"]) * 100
            reduce_g = min(reduce_g, item["grams"] - item["min_g"])
            item["grams"] = max(item["min_g"], item["grams"] - round(reduce_g))
            pro_excess -= reduce_g / 100 * item["pro100"]

    # --- Step 6: HARD CALORIE CEILING (NEVER exceed target) ---
    target_cal = target_macros["calories"]
    
    def _calc_cal():
        return sum(round(i["grams"] / 100 * i["cal100"]) for i in items if i["grams"] > 0 and i["cat"] != "skip")
    
    # 1g-step reduction loop: absolutely guarantee cal <= target
    safety = 0
    while _calc_cal() > target_cal and safety < 500:
        safety += 1
        # Priority: cut fat sources first, then carbs, then protein last
        candidates = [i for i in items if i["cat"] in FAT_CATS and i["grams"] > max(i["min_g"], 1)]
        if not candidates:
            candidates = [i for i in items if i["cat"] in CARB_CATS and i["grams"] > max(i["min_g"], 1)]
        if not candidates:
            candidates = [i for i in items if i["cat"] in OTHER_CATS and i["grams"] > max(i["min_g"], 1)]
        if not candidates:
            candidates = [i for i in items if i["cat"] in PRO_CATS and i["grams"] > max(i["min_g"], 1)]
        if not candidates:
            break
        best = max(candidates, key=lambda x: x["cal100"])
        best["grams"] -= 1

    # --- Step 7: Build clean result ---
    # Natural unit conversions for display
    UNIT_CONVERSIONS = {
        "egg":      lambda g: f"{max(1, round(g / 50))} eggs",      # 1 egg ≈ 50g
        "milk":     lambda g: f"{round(g / 100, 1)} dl",            # 100g milk ≈ 1 dl
    }
    # Items where dl makes more sense than grams (only true liquids)
    DL_ITEMS = {"cream", "sour cream"}
    
    result = []
    for item in items:
        if item["cat"] == "skip" or item["grams"] <= 0:
            continue
        # Drop ingredients below their minimum realistic portion
        min_g = PORTION_LIMITS.get(item["cat"], (0, 999))[0]
        if item["grams"] < min_g:
            continue
        g = item["grams"]
        mult = g / 100.0
        
        # Smart amount formatting
        name_lower = item["name"].lower()
        if name_lower in UNIT_CONVERSIONS:
            amount = UNIT_CONVERSIONS[name_lower](g)
        elif name_lower in DL_ITEMS:
            amount = f"{round(g / 100, 1)} dl"
        else:
            amount = f"{int(g)}g"
        
        result.append({
            "name": item["name"],
            "amount": amount,
            "grams": g,
            "calories": round(item["cal100"] * mult),
            "protein": round(item["pro100"] * mult),
            "carbs": round(item["carb100"] * mult),
            "fat": round(item["fat100"] * mult),
        })

    return result


# ===== AI MATPLAN-ASSISTENT: Personlig chat før planlegging =====
@app.post("/api/mealplan/chat")
async def mealplan_chat(request: schemas.MealPlanChatRequest, current_user: models.User = Depends(auth.get_current_user)):
    """AI-agent som hilser brukeren, spør om ønsker, og oppsummerer preferanser."""
    
    user_name = current_user.name or current_user.email.split("@")[0]
    profile = request.profile or {}
    
    # 0. Sjekk progress graf differanse
    progress_status = "ON_TRACK"
    diff = 0.0
    try:
        target = db.query(models.TargetWeight).filter(models.TargetWeight.user_id == current_user.id).first()
        latest_log = db.query(models.WeightLog).filter(models.WeightLog.user_id == current_user.id).order_by(models.WeightLog.date.desc()).first()
        if target and target.start_weight and target.target_weight and latest_log:
            current_weight = latest_log.weight
            weeks = float(profile.get('targetWeeks', 12))
            weekly_delta = (target.start_weight - target.target_weight) / weeks
            
            num_logs = db.query(models.WeightLog).filter(models.WeightLog.user_id == current_user.id).count()
            expected_weight = target.start_weight - (weekly_delta * num_logs)
            
            diff = current_weight - expected_weight
            
            if diff > 0.5:
                progress_status = f"BEHIND_SCHEDULE: Expected weight was {expected_weight:.1f}kg, but actual is {current_weight:.1f}kg. This means the user has hit a weight-loss PLATEAU or hasn't lost enough."
            elif diff < -0.5:
                progress_status = f"AHEAD_OF_SCHEDULE: Expected weight was {expected_weight:.1f}kg, but actual gives {current_weight:.1f}kg. They are losing weight FASTER than planned."
    except Exception as e:
        pass
        
    system_prompt = f"""You are the FittPal AI assistant, a friendly, motivating, and casual English nutrition coach.
You are talking to the user named {user_name}.

USER'S PROFILE:
- Gender: {profile.get('gender', 'Unknown')}
- Age: {profile.get('age', '?')} years
- Weight: {profile.get('weight', '?')} kg → Target Weight: {profile.get('targetWeight', '?')} kg
- Goal: {profile.get('goal', 'Unknown')}
- Diet: {profile.get('diet', 'Mixed')}
- Allergies: {profile.get('allergies', 'None')}
- PROGRESS CHECK (READ GRAPH GAP): {progress_status}

TASK:
1. If this is the FIRST message (user hasn't typed anything yet): Greet the user personally by name. 
   - If request.current_week > 1, enthusiastically congratulate them on reaching Week {request.current_week}.
   - IF PROGRESS CHECK says BEHIND_SCHEDULE: Mention the plateau ("I see we're slightly behind our target line this week, but don't worry, the system will auto-adjust by tightening the calories slightly to break the plateau!").
   - IF PROGRESS CHECK says AHEAD_OF_SCHEDULE: Praise them ("Wow, you're actually ahead of schedule on the graph! Your metabolism is on fire, so the system is adding a few extra calories so we don't lose muscle!").
   - Finally, explicitly ask two questions: 1) Are there any specific foods or meals you really LIKE and want included this coming week? 2) Is there anything you DISLIKE and want us to avoid?
    If current_week == 1 or not provided, just warmly welcome them to week 1 and ask the same two questions.
2. If the user HAS written requests: Confirm that you understand the requests, ask a follow-up question if there is anything else they want, or say that you are ready to create the plan.
3. If the user says they are done, have no more requests, or tell you to "start" or "generate": Briefly summarize what you will focus on in the plan and conclude that you are ready.

IMPORTANT RULES:
- Be brief and friendly (max 3-4 sentences per reply)
- Use English and some emojis to make it personal
- NEVER generate the meal plan itself. You are only collecting requests.
- If it is the last message (user is done, or says "start"), you MUST include the exact word [READY] anywhere in your reply, followed by a short summary of the preferences.
"""
    
    messages_for_ai = [{"role": "system", "content": system_prompt}]
    
    # Sørg for at samtalen alltid starter med en "user"-melding
    trigger_inserted = False
    
    for msg in request.messages:
        # Hvis første melding vi prosesserer er assistant, må vi sette inn triggeren først
        if not trigger_inserted and msg.role == "assistant":
            messages_for_ai.append({"role": "user", "content": "Hi, I want to create a new diet plan!"})
            trigger_inserted = True
            
        messages_for_ai.append({"role": msg.role, "content": msg.content})
    
    # Hvis ingen meldinger finnes (første samtale)
    if not request.messages or (len(request.messages) == 0):
        messages_for_ai.append({"role": "user", "content": "Hi, I want to create a new diet plan!"})
    
    ai_response = None
    
    # Prøv Groq først (raskere for chat)
    if groq_client:
        try:
            def call_groq_chat():
                return groq_client.chat.completions.create(
                    model="llama-3.3-70b-versatile",
                    messages=messages_for_ai,
                    temperature=0.7, max_tokens=300
                )
            response = await asyncio.to_thread(call_groq_chat)
            ai_response = response.choices[0].message.content
        except Exception as e:
            logging.error(f"Groq chat failed: {e}")
            print(f"GROQ ERROR: {e}")
    
    # Fallback til Gemini
    if not ai_response and client:
        try:
            user_msgs = "\n".join(f"{m['role']}: {m['content']}" for m in messages_for_ai if m['role'] != 'system')
            def call_gemini_chat():
                return client.models.generate_content(
                    model='gemini-2.5-flash',
                    contents=user_msgs,
                    config=types.GenerateContentConfig(
                        system_instruction=system_prompt,
                        temperature=0.7, max_output_tokens=300
                    )
                )
            response = await asyncio.to_thread(call_gemini_chat)
            ai_response = response.text
        except Exception as e:
            logging.error(f"Gemini chat failed: {e}")
            print(f"GEMINI ERROR: {e}")
    
    if not ai_response:
        ai_response = f"Hi {user_name}! 👋 I am ready to create your diet plan. Are there any specific foods you'd like to focus on, or anything you don't like?"
    
    # Sjekk om AI-en har markert at brukeren er ferdig
    is_ready = "[READY]" in ai_response.upper() or "[READY]" in ai_response
    clean_response = ai_response.replace("[READY]", "").replace("[ready]", "").strip() if is_ready else ai_response
    
    return {
        "response": clean_response,
        "is_ready": is_ready,
        "preferences_summary": clean_response if is_ready else None
    }


# ===== PROFIL-PERSISTENS: Hydrer chat på neste sesjon =====
@app.get("/api/profile")
def get_profile(current_user: models.User = Depends(auth.get_current_user)):
    """Returns the user's persisted chat-collected profile fields. Empty object on first visit."""
    try:
        return {"profile": json.loads(current_user.profile_data or "{}")}
    except (json.JSONDecodeError, TypeError):
        return {"profile": {}}


# ===== AI PROFIL-ASSISTENT: Chat-first onboarding =====
@app.post("/api/profile/chat")
async def profile_chat(
    request: schemas.MealPlanChatRequest,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(auth.get_current_user),
):
    """AI-assisted profile setup — extracts profile fields from conversation and persists them."""

    user_name = current_user.name or current_user.email.split("@")[0]

    # Hydrate from persisted profile_data first, then overlay anything the frontend
    # explicitly sent. Frontend wins so the user can change values mid-session.
    try:
        stored_profile = json.loads(current_user.profile_data or "{}")
    except (json.JSONDecodeError, TypeError):
        stored_profile = {}
    profile = {**stored_profile, **(request.profile or {})}

    already_known = {k: v for k, v in profile.items() if v and str(v).strip()}
    timeframe = recommend_weight_timeframe(profile.get('weight'), profile.get('targetWeight'))

    if timeframe and timeframe["kind"] in ("loss", "gain"):
        basics_known = all(profile.get(k) for k in ("gender", "age", "height", "activityLevel"))
        if not basics_known:
            timeframe_block = (
                f"\nRECOMMENDED TIMEFRAME:\n"
                f"You have weight and target weight, but body basics (gender, age, height, activityLevel) are still missing.\n"
                f"DO NOT MENTION ANY NUMBER OF WEEKS. Say you'll suggest a timeline once you know more, and ask for the missing basics.\n"
            )
        else:
            timeframe_block = (
                f"\nRECOMMENDED TIMEFRAME (ready to propose):\n"
                f"- Goal type: weight {timeframe['kind']} ({timeframe['kg_to_change']} kg to change)\n"
                f"- Recommend: ~{timeframe['recommended_weeks']} weeks (sustainable rate ~{timeframe['rate_ideal']} kg/week)\n"
                f"- Safe range: {timeframe['min_weeks']}-{timeframe['max_weeks']} weeks ({timeframe['rate_low']}-{timeframe['rate_high']} kg/week)\n"
                f"- Why: {timeframe['reasoning']}\n"
                f"- DO NOT accept a targetWeeks that pushes the rate above {timeframe['rate_high']} kg/week — explain the risk and counter-propose a safer number.\n"
            )

            # If the user has already picked a targetWeeks, compute the ACTUAL rate
            # so the AI doesn't hallucinate (LLMs are bad at on-the-fly arithmetic).
            try:
                chosen_weeks = float(profile.get('targetWeeks') or 0)
            except (TypeError, ValueError):
                chosen_weeks = 0
        if chosen_weeks > 0:
            actual_rate = timeframe["kg_to_change"] / chosen_weeks
            within_safe = timeframe["rate_low"] <= actual_rate <= timeframe["rate_high"]
            weeks_str = str(int(chosen_weeks)) if chosen_weeks.is_integer() else f"{chosen_weeks:.1f}"
            timeframe_block += (
                f"- USER'S CHOSEN TIMEFRAME: {weeks_str} weeks → actual rate = {actual_rate:.2f} kg/week "
                f"({'within' if within_safe else 'OUTSIDE'} safe range)\n"
                f"- CRITICAL: when referring to the rate in your next reply, quote {actual_rate:.2f} kg/week — NOT the recommended {timeframe['rate_ideal']} kg/week. "
                f"The {timeframe['rate_ideal']} kg/week was only the midpoint suggestion; the user picked a different number of weeks, so the actual rate is different.\n"
            )
    elif timeframe and timeframe["kind"] == "maintain":
        timeframe_block = (
            f"\nRECOMMENDED TIMEFRAME: their goal weight matches current weight — propose ~12 weeks for a recomposition/habit-building cycle.\n"
        )
    else:
        timeframe_block = "\nRECOMMENDED TIMEFRAME: not yet computable — first collect current weight and goal weight, then a recommendation will appear here next turn.\n"

    REQUIRED_FIELDS = ["weight", "targetWeight", "targetWeeks", "gender", "age", "height", "activityLevel", "goal", "days", "split", "level", "diet", "cardio"]
    missing_fields = [f for f in REQUIRED_FIELDS if not already_known.get(f)]
    is_returning = bool(already_known)
    is_complete_profile = is_returning and not missing_fields
    is_first_turn = not request.messages or len(request.messages) == 0

    if is_complete_profile:
        mode = "RETURNING_COMPLETE"
        mode_instruction = (
            "All required fields are already known. Greet them as a returning user, briefly mention 1-2 known facts (e.g. weight + goal), "
            "and ask if they want to generate this week's plan or change anything first. Do NOT re-ask any required field."
        )
    elif is_returning:
        mode = "RETURNING_PARTIAL"
        mode_instruction = (
            f"This is a returning user with partial data. Greet them briefly (e.g. \"Welcome back, {user_name}!\"), mention 1-2 known facts, "
            f"and ask for ALL remaining missing fields in ONE message: {', '.join(missing_fields)}. "
            f"Present them as a simple numbered list so the user can answer everything at once. "
            f"Do NOT re-ask any field already in ALREADY EXTRACTED."
        )
    elif is_first_turn:
        mode = "FRESH_FIRST_MESSAGE"
        mode_instruction = (
            f"Genuine fresh user — nothing known. Warmly greet {user_name}, briefly introduce yourself as FitPal AI (1 sentence), "
            f"then ask for ALL of the following in ONE message as a numbered list: current weight, goal weight, gender, age, height, "
            f"activity level, fitness goal, gym days per week, training split, experience level, diet type, and any allergies. "
            f"Do NOT ask targetWeeks — the system calculates a safe timeframe automatically. Do NOT invent any numbers."
        )
    else:
        mode = "ONBOARDING_IN_PROGRESS"
        mode_instruction = (
            f"Mid-onboarding. Acknowledge what the user just said, extract ALL new fields from their reply. "
            f"If fields are still missing, ask for ALL remaining ones in ONE message as a list: "
            f"{', '.join(missing_fields) if missing_fields else 'none — confirm and offer to generate the plan'}."
        )

    system_prompt = f"""You are FitPal AI, a friendly, motivating English fitness onboarding assistant.
You are helping {user_name} set up their fitness profile through natural conversation.

CONVERSATION MODE: {mode}
{mode_instruction}

ALREADY EXTRACTED (treat these as known facts — NEVER re-ask):
{json.dumps(already_known, indent=2) if already_known else "Nothing yet — fresh conversation."}

STILL MISSING (required fields not yet known): {', '.join(missing_fields) if missing_fields else "none"}
{timeframe_block}

FIELDS YOU MUST COLLECT (ask ALL missing ones in a single message as a numbered list):
- weight: current body weight in kg (number)
- targetWeight: goal weight in kg (number)
- targetWeeks: DO NOT ask directly — the system computes a safe timeframe automatically
- gender: exactly "Male" or "Female"
- age: number
- height: number in cm
- activityLevel: exactly one of "Sedentary", "Lightly active", "Moderately active", "Very active", "Extremely active"
- goal: exactly one of "Weight loss", "Muscle gain", "Endurance"
- days: number 1-7 (gym days per week)
- split: exactly one of "Push/Pull/Legs", "Full body", "Upper/Lower", "Bro split"
- level: exactly one of "Beginner", "Intermediate", "Advanced"
- diet: exactly one of "Mixed", "Intermittent Fasting", "Keto", "Vegan", "Carnivore"
- allergies: text string or ""
- cardio: exactly one of "None", "Light", "Moderate", "Heavy". Ask this alongside other fields. Suggest a default based on goal (Weight loss → "Light", Muscle gain → "None", Endurance → "Moderate") but let the user choose.

RULES:
1. Be brief and friendly. Use emojis.
2. EFFICIENCY IS KEY: Ask for ALL missing fields in ONE message. Use a numbered list if many fields are missing. The user should answer everything in a single reply. Include cardio in the list.
3. Follow the CONVERSATION MODE instruction above exactly. Never re-ask a field in ALREADY EXTRACTED. Never invent numbers.
4. TIMEFRAME: Do NOT ask the user for targetWeeks. When the RECOMMENDED TIMEFRAME block has numbers and all basics are known, briefly mention the suggestion (e.g. "I'd recommend ~13 weeks") and set targetWeeks automatically. NEVER invent week numbers — only quote from the RECOMMENDED TIMEFRAME block.
5. When you learn new info, include it in extracted_fields with EXACT values from the field lists above. ONLY extract if the user EXPLICITLY stated it — never infer or guess.
6. ANTI-HALLUCINATION: Only reference values that appear in ALREADY EXTRACTED. If not there, do NOT mention it as known.
7. When ALL required fields are known: briefly confirm key details, set targetWeeks from RECOMMENDED TIMEFRAME, ask if they have any food preferences or workout requests, and set profile_complete to true.
8. If user says "just generate" or similar, fill reasonable defaults for missing fields and set profile_complete to true.
9. MAPPING: "mixed"/"normal" → "Mixed", "IF"/"intermittent" → "Intermittent Fasting", "lose weight"/"cut" → "Weight loss", "build muscle"/"bulk" → "Muscle gain", "ppl" → "Push/Pull/Legs", "fullbody" → "Full body", "bro" → "Bro split", "beginner"/"new" → "Beginner", "sedentary"/"desk job" → "Sedentary", "moderate"/"3-5x" → "Moderately active"
10. CARDIO MAPPING: If user explicitly mentions cardio preference: "no cardio"/"none" → "None", "light"/"easy"/"walking" → "Light", "moderate"/"some cardio"/"jogging" → "Moderate", "heavy"/"lots of cardio"/"HIIT"/"running" → "Heavy". Only extract if user explicitly says something about cardio.

RESPOND IN THIS EXACT JSON FORMAT:
{{"response": "your message", "extracted_fields": {{}}, "profile_complete": false, "user_preferences": ""}}

Only include fields in extracted_fields that you learned NEW info about in THIS exchange.
When profile_complete is true, user_preferences should summarize all food/workout preferences collected."""

    messages_for_ai = [{"role": "system", "content": system_prompt}]
    
    if not request.messages or len(request.messages) == 0:
        messages_for_ai.append({"role": "user", "content": "Hi! I want to set up my fitness profile."})
    else:
        trigger_inserted = False
        for msg in request.messages:
            if not trigger_inserted and msg.role == "assistant":
                messages_for_ai.append({"role": "user", "content": "Hi! I want to set up my fitness profile."})
                trigger_inserted = True
            messages_for_ai.append({"role": msg.role, "content": msg.content})
    
    ai_response = None
    extracted_fields = {}
    profile_complete = False
    user_preferences = ""
    
    def parse_chat_json(raw: str) -> dict:
        """Parse model JSON. Falls back to extracting just `response` via regex when truncated."""
        try:
            return json.loads(raw)
        except json.JSONDecodeError:
            pass
        # Try complete (closing-quote) match first
        m = re.search(r'"response"\s*:\s*"((?:[^"\\]|\\.)*)"', raw, re.DOTALL)
        if m:
            try:
                return {"response": json.loads(f'"{m.group(1)}"')}
            except json.JSONDecodeError:
                return {"response": m.group(1)}
        # Truncated: capture body up to the natural end of stream
        m = re.search(r'"response"\s*:\s*"((?:[^"\\]|\\.)*)$', raw, re.DOTALL)
        if m:
            text = m.group(1).rstrip().rstrip(',').rstrip()
            try:
                text = json.loads(f'"{text}"')
            except json.JSONDecodeError:
                pass
            return {"response": text + " …"}
        return {"response": raw}

    # Try best model across all keys first, then fall back to next model
    for model_name in GROQ_MODELS:
        if ai_response:
            break
        for gc_idx, gc in enumerate(groq_clients):
            if ai_response:
                break
            try:
                def call_groq(c=gc, m=model_name):
                    return c.chat.completions.create(
                        model=m,
                        messages=messages_for_ai,
                        temperature=0.7,
                        max_tokens=900,
                        response_format={"type": "json_object"}
                    )
                response = await asyncio.to_thread(call_groq)
                raw = response.choices[0].message.content
                parsed = parse_chat_json(raw)
                ai_response = parsed.get("response") or ""
                extracted_fields = parsed.get("extracted_fields", {}) or {}
                profile_complete = parsed.get("profile_complete", False)
                user_preferences = parsed.get("user_preferences", "") or ""
                if ai_response:
                    logging.info(f"Profile chat handled by key#{gc_idx+1} → {model_name}")
            except Exception as e:
                logging.warning(f"Groq key#{gc_idx+1} {model_name} failed: {e}")

    # Fallback to Gemini
    if not ai_response and client:
        try:
            user_msgs = "\n".join(f"{m['role']}: {m['content']}" for m in messages_for_ai if m['role'] != 'system')
            def call_gemini():
                return client.models.generate_content(
                    model='gemini-2.5-flash',
                    contents=user_msgs,
                    config=types.GenerateContentConfig(
                        system_instruction=system_prompt,
                        temperature=0.7,
                        max_output_tokens=900,
                        response_mime_type="application/json"
                    )
                )
            response = await asyncio.to_thread(call_gemini)
            raw = response.text
            parsed = parse_chat_json(raw)
            ai_response = parsed.get("response") or ""
            extracted_fields = parsed.get("extracted_fields", {}) or {}
            profile_complete = parsed.get("profile_complete", False)
            user_preferences = parsed.get("user_preferences", "") or ""
        except Exception as e:
            logging.warning(f"Gemini profile chat failed: {e}")
    
    if not ai_response:
        # AI failed — try to extract fields locally from the user's latest message
        last_user_msg = ""
        for msg in reversed(request.messages or []):
            if msg.role == "user":
                last_user_msg = msg.content.lower()
                break
        
        if last_user_msg:
            import re
            # Try to extract weight values
            weight_matches = re.findall(r'(\d{2,3})\s*(?:kg|to|til|\s)', last_user_msg + " ")
            if len(weight_matches) >= 2:
                extracted_fields["weight"] = weight_matches[0]
                extracted_fields["targetWeight"] = weight_matches[1]
            elif len(weight_matches) == 1 and not already_known.get("weight"):
                extracted_fields["weight"] = weight_matches[0]
            
            # Goal
            if any(w in last_user_msg for w in ["loss", "lose", "cut", "tap"]):
                extracted_fields["goal"] = "Weight loss"
            elif any(w in last_user_msg for w in ["gain", "bulk", "muscle"]):
                extracted_fields["goal"] = "Muscle gain"
            
            # Gender
            if "male" in last_user_msg or "mann" in last_user_msg or "man" in last_user_msg:
                extracted_fields["gender"] = "Male"
            elif "female" in last_user_msg or "kvinne" in last_user_msg or "woman" in last_user_msg:
                extracted_fields["gender"] = "Female"
            
            # Split
            if "bro" in last_user_msg:
                extracted_fields["split"] = "Bro split"
            elif "ppl" in last_user_msg or "push" in last_user_msg:
                extracted_fields["split"] = "Push/Pull/Legs"
            elif "full" in last_user_msg:
                extracted_fields["split"] = "Full body"
            elif "upper" in last_user_msg:
                extracted_fields["split"] = "Upper/Lower"
            
            # Level
            if "beginner" in last_user_msg or "nybegynner" in last_user_msg:
                extracted_fields["level"] = "Beginner"
            elif "intermediate" in last_user_msg:
                extracted_fields["level"] = "Intermediate"
            elif "advanced" in last_user_msg:
                extracted_fields["level"] = "Advanced"
            
            # Diet
            if "mixed" in last_user_msg or "normal" in last_user_msg:
                extracted_fields["diet"] = "Mixed"
            elif "keto" in last_user_msg:
                extracted_fields["diet"] = "Keto"
            elif "vegan" in last_user_msg:
                extracted_fields["diet"] = "Vegan"
            
            # Days
            day_match = re.search(r'(\d)\s*(?:days?|dager?|x|times?|weeks?|ganger)', last_user_msg)
            if day_match:
                extracted_fields["days"] = day_match.group(1)
            
            # Age
            age_match = re.search(r'(\d{2})\s*(?:years?|år|old)', last_user_msg)
            if age_match:
                extracted_fields["age"] = age_match.group(1)
            
            # Height
            height_match = re.search(r'(\d{3})\s*(?:cm)?', last_user_msg)
            if height_match:
                extracted_fields["height"] = height_match.group(1)

            # Build a smart response
            all_known = {**already_known, **extracted_fields}
            still_missing = [f for f in REQUIRED_FIELDS if f != "targetWeeks" and not all_known.get(f)]
            
            if not still_missing:
                ai_response = f"Got it, {user_name}! 💪 I have everything I need. Let me set up your plan!"
                profile_complete = True
                # Set targetWeeks from timeframe
                tf = recommend_weight_timeframe(all_known.get('weight'), all_known.get('targetWeight'))
                if tf and tf.get('recommended_weeks'):
                    extracted_fields["targetWeeks"] = str(tf['recommended_weeks'])
            elif extracted_fields:
                ai_response = f"Thanks {user_name}! 👍 Got most of your details. I still need: {', '.join(still_missing)}. Can you fill those in?"
            else:
                ai_response = f"Hey {user_name}! 👋 I'm FitPal AI. Let's get you set up! What's your current weight and goal weight?"
        else:
            ai_response = f"Hey {user_name}! 👋 I'm FitPal AI. Let's get you set up! What's your current weight and goal weight?"

    # Persist any newly extracted fields (and user_preferences when profile_complete)
    # so the chat picks up where it left off next session.
    persisted = {**stored_profile, **(extracted_fields or {})}
    if profile_complete and user_preferences:
        persisted["user_preferences"] = user_preferences
    if persisted != stored_profile:
        current_user.profile_data = json.dumps(persisted)
        db.commit()

    return {
        "response": ai_response,
        "extracted_fields": extracted_fields,
        "profile_complete": profile_complete,
        "user_preferences": user_preferences
    }


# ===== AI TRENINGS-ASSISTENT: Personlig chat før trening genereres =====
@app.post("/api/workout/chat")
async def workout_chat(request: schemas.MealPlanChatRequest, current_user: models.User = Depends(auth.get_current_user)):
    """AI-agent for å samle preferanser om treningsdager og splitt før generering."""
    
    user_name = current_user.name or current_user.email.split("@")[0]
    profile = request.profile or {}
    
    system_prompt = f"""You are the FittPal AI assistant, a friendly, motivating, and casual English personal trainer.
You are talking to the user named {user_name}.

USER'S WORKOUT PROFILE:
- Goal: {profile.get('goal', 'Unknown')}
- Split: {profile.get('split', 'Unknown')}
- Training Days target: {profile.get('days', '?')} days/week
- Level: {profile.get('level', 'Unknown')}

TASK:
1. If this is the FIRST message (user hasn't typed anything yet): Greet them and refer to their chosen split ({profile.get('split', '')}) and days ({profile.get('days', '')}). If request.current_week and request.current_week > 1, enthusiastically congratulate them on absolutely crushing the previous week and reaching Week {request.current_week}. Then explicitly ask them if they have any specific days they prefer to workout *this* week, and if they have any preference on which muscle groups to train on those days.
    If current_week == 1 or not provided, just warmly welcome them to week 1 and ask the same scheduling questions.
3. If the user says they are done, have no preferences, or tell you to "start": Confirm you understand, and ask if they are ready to generate the plan.

IMPORTANT RULES:
- Be brief and friendly (max 3-4 sentences per reply)
- Use English and emojis to make it personal
- NEVER generate the workout plan itself. You are only collecting schedule preferences.
- If it is the last message (user is done, or says "start"), you MUST include the exact word [READY] anywhere in your reply, followed by a short summary of their preferred days and muscle groups.
"""
    
    messages_for_ai = [{"role": "system", "content": system_prompt}]
    
    trigger_inserted = False
    for msg in request.messages:
        if not trigger_inserted and msg.role == "assistant":
            messages_for_ai.append({"role": "user", "content": "Hi, I want to create a new workout plan!"})
            trigger_inserted = True
        messages_for_ai.append({"role": msg.role, "content": msg.content})
    
    if not request.messages or len(request.messages) == 0:
        messages_for_ai.append({"role": "user", "content": "Hi, I want to create a new workout plan!"})
    
    ai_response = None
    
    if groq_client:
        try:
            def call_groq_chat():
                return groq_client.chat.completions.create(
                    model="llama-3.3-70b-versatile",
                    messages=messages_for_ai,
                    temperature=0.7, max_tokens=300
                )
            response = await asyncio.to_thread(call_groq_chat)
            ai_response = response.choices[0].message.content
        except Exception as e:
            logging.error(f"Groq workout chat failed: {e}")
            
    if not ai_response and client:
        try:
            user_msgs = "\n".join(f"{m['role']}: {m['content']}" for m in messages_for_ai if m['role'] != 'system')
            def call_gemini_chat():
                return client.models.generate_content(
                    model='gemini-2.5-flash',
                    contents=user_msgs,
                    config=types.GenerateContentConfig(
                        system_instruction=system_prompt,
                        temperature=0.7, max_output_tokens=300
                    )
                )
            response = await asyncio.to_thread(call_gemini_chat)
            ai_response = response.text
        except Exception as e:
            logging.error(f"Gemini workout chat failed: {e}")
            
    if not ai_response:
        ai_response = f"Hi {user_name}! 👋 I am ready to create your workout plan. What days would you prefer to train, and what do you want to train on those days?"
        
    is_ready = "[READY]" in ai_response.upper() or "[READY]" in ai_response
    clean_response = ai_response.replace("[READY]", "").replace("[ready]", "").strip() if is_ready else ai_response
    
    return {
        "response": clean_response,
        "is_ready": is_ready,
        "preferences_summary": clean_response if is_ready else None
    }


# ===== SMART PLANLEGGER: AI velger fra fitness-DB + lokal data =====
@app.post("/api/generate/diet_plan")
async def generate_diet_plan(request: schemas.FullPlanRequest, db: Session = Depends(get_db), current_user: models.User = Depends(auth.get_current_user)):
    """Genererer 7-dagers diettplan: AI velger sunne måltider fra lokal DB.
    Tar hensyn til opplastede dokumenter (blodprøver, legeerklæringer etc.)."""
    
    # 0. Sjekk progress graf differanse ift plan
    progress_diff = 0.0
    current_weight = float(request.weight)
    try:
        target = db.query(models.TargetWeight).filter(models.TargetWeight.user_id == current_user.id).first()
        latest_log = db.query(models.WeightLog).filter(models.WeightLog.user_id == current_user.id).order_by(models.WeightLog.date.desc()).first()
        if target and target.start_weight and target.target_weight and latest_log:
            current_weight = latest_log.weight
            weeks = float(request.targetWeeks) if request.targetWeeks else 12.0
            weekly_delta = (target.start_weight - target.target_weight) / weeks
            
            # Bruk antall logger som proxy for "gjeldende uke" i referanselinjen
            num_logs = db.query(models.WeightLog).filter(models.WeightLog.user_id == current_user.id).count()
            expected_weight = target.start_weight - (weekly_delta * num_logs)
            
            # Positiv diff = Man er tyngre enn planlagt (platå / henger bak)
            # Negativ diff = Man er lettere enn planlagt (foran skjema)
            progress_diff = current_weight - expected_weight
            logging.info(f"📈 Progress Diff kalkulert: {progress_diff:.2f} kg (Faktisk: {current_weight}, Forventet: {expected_weight})")
    except Exception as e:
        logging.warning(f"Kunne ikke beregne progress_diff: {e}")

    # 1. Beregn dagsmål lokalt (ren matte, ingen AI, med platå-korreksjon)
    daily_targets = calculate_daily_targets(
        gender=request.gender,
        age=float(request.age),
        weight=current_weight,
        height=float(request.height),
        goal=request.goal,
        activity_factor=get_activity_factor(getattr(request, 'activityLevel', None)),
        progress_diff=progress_diff,
        cardio=getattr(request, 'cardio', None) or "None"
    )
    logging.info(f"📊 Lokalt beregnede dagsmål (Kompensert): {daily_targets}")
    
    # 2. Hent brukerens opplastede dokumenter (blodprøver, legeerklæringer etc.)
    doc_context = ""
    medical_msgs = []
    try:
        user_docs = db.query(models.UserDocument).filter(
            models.UserDocument.user_id == current_user.id
        ).order_by(models.UserDocument.created_at.desc()).limit(5).all()
        
        if user_docs:
            doc_summaries = []
            for doc in user_docs:
                medical_msgs.append(doc.summary)
                doc_summaries.append(f"- [{doc.doc_type}] {doc.summary}")
            doc_context = "\n\nOPPLASTEDE HELSEDOKUMENTER:\n" + "\n".join(doc_summaries)
            doc_context += "\n\nVIKTIG: Ta hensyn til informasjonen i dokumentene ovenfor når du velger måltider!"
            logging.info(f"📋 {len(user_docs)} dokumenter inkludert i planleggingen")
    except Exception as doc_err:
        logging.warning(f"Kunne ikke hente dokumenter: {doc_err}")
    
    # 3. Filtrer tilgjengelige måltider basert på diett/allergier
    import random
    
    is_vegetarian = any(v in (request.diet or "").lower() for v in ["vegetar", "vegan", "plantebasert"])
    allergy_words = [a.strip().lower() for a in (request.allergies or "").split(",") if a.strip()]

    # HENT FRA DB ELLER FALLBACK
    all_meals_pool = list(FITNESS_MEALS)
    for m in VEGETARIAN_MEALS:
        all_meals_pool.append({**m, "is_vegetarian": True})

    db_meals = db.query(models.MealRecipe).all()
    if db_meals:
        for m in db_meals:
            try:
                ing_list = json.loads(m.ingredients_json) if m.ingredients_json else []
                all_meals_pool.append({
                    "type": m.meal_type, "name": m.name, "prep": m.prep_instructions,
                    "ingredients": ing_list, "is_vegetarian": (m.is_vegetarian == 1),
                    "image": m.image_url, "video": m.video_url
                })
            except Exception: continue
    
    available_meals = {"Breakfast": [], "Lunch": [], "Dinner": [], "Late Snack": []}
    for meal in all_meals_pool:
        ing_names = " ".join(name for name, _ in meal.get("ingredients", [])).lower()
        if any(a in ing_names for a in allergy_words):
            continue
        if is_vegetarian and not meal.get("is_vegetarian", False):
            meat = ["chicken", "beef", "salmon", "cod", "ground beef", "kalkun", "tuna", "ham", "salami"]
            if any(m in ing_names for m in meat):
                continue
        if meal["type"] in available_meals:
            available_meals[meal["type"]].append(meal["name"])
    
    # 4. LA AI PLUKKE MÅLTIDER FRA DATABASEN (med variasjon + dokumenthensyn)
    ai_picks = None
    
    meal_list_str = ""
    for mt, names in available_meals.items():
        random.shuffle(names)
        meal_list_str += f"\n{mt}: {', '.join(names)}"
    
    # Tilfeldig seed for variasjon mellom genereringer
    variation_seed = random.randint(1, 1000)
    
    # Brukerens spesielle ønsker fra AI-chatten
    pref_context = ""
    if request.user_preferences:
        pref_context = f"\n\nBRUKERENS SPESIELLE ØNSKER FOR DENNE UKEN:\n{request.user_preferences}\nVIKTIG: Ta hensyn til disse ønskene, MEN med variasjon! Hvis brukeren liker en ingrediens (f.eks. cottage cheese, salmon), bruk den i MAKS 1 måltid per dag. Spred favorittene utover hele uken. Aldri gi 2-3 måltider på samme dag med samme hovedingrediens!\n"
    
    pick_prompt = f"""Brukerinfo: {request.gender}, {request.age} år, {request.weight}kg, mål: {request.goal}
Diett: {request.diet} | Allergier: {request.allergies or 'Ingen'}
{doc_context}{pref_context}

TILGJENGELIGE MÅLTIDER I DATABASEN:{meal_list_str}

OPPGAVE: Velg 4 måltider per dag (Frokost, Lunsj, Middag, Kveldsmat) for 7 dager.

REGLER (EKSTREMT VIKTIG - FØLG ALLE):
1. BRUK KUN OPPSKRIFTER FRA DATABASEN: Du MÅ bruke måltider fra listen over. Ikke finn opp egne kombinasjoner. Ingrediensene i hvert måltid skal være de SAMME som i databasen.
2. PROTEIN ER HOVEDFOKUS: Hvert måltid MÅ ha en sterk proteinkilde (egg, chicken, salmon, cod, beef, cottage cheese, skyr, tuna). Protein skal alltid være den viktigste ingrediensen.
   ALLE måltider MÅ også ha en karbokilde (oats, bread, rice, pasta, potato, tortilla, quinoa, fruit). Aldri server kun protein og vegetables uten karbo.
3. TILLATTE SMÅ JUSTERINGER: Du har KUN lov til å gjøre disse byttene:
   - Bytte et berries mot et annet berries (strawberries↔blueberries↔raspberries)
   - Bytte en grønnsak mot en annen grønnsak (spinach↔broccoli↔carrot↔bell pepper)
   - Bytte en fruit mot en annen fruit (apple↔banana)
   - ALDRI bland kategorier (ALDRI kombiner f.eks cottage cheese med spinach og orange - det smaker ikke godt sammen!)
4. MATPARING: Ingredienser MÅ passe godt sammen smaksmessig. Meieri (yogurt/cottage cheese/skyr) passer med fruit og berries, IKKE med vegetables. Egg/kjøtt passer med vegetables og bread, IKKE med berries/fruit.
5. NED I VEKT ("tap"): Fjern cheese, nøtter, butter eller oil fra oppskrifter. Erstatt med ekstra vegetables eller berries.
6. MIDDAGER: Må ha protein + karbo (rice/potato/pasta) + minst 2 vegetables.
7. VARIASJON (seed={variation_seed}): Varier valgene gjennom uken. Aldri samme middag to dager på rad.
8. DOKUMENTER: Tilpass for medisinske behov (jernmangel, diabetes etc.) hvis dokumenter er lastet opp.
9. SPESIFIKKE NAVN (KRITISK): Du MÅ bruke spesifikke ingrediensnavn. Generiske ord som "fruit", "greens", "vegetables", "berries", "salad" er FORBUDT og vil skape FEIL i systemet. Skriv ALLTID den eksakte matvaren: "spinach" (ikke "greens"), "blueberries" (ikke "berries"), "apple" (ikke "fruit"). Gyldige navn: spinach, broccoli, carrot, bell pepper, cucumber, tomato, onion, blueberries, strawberries, raspberries, apple, banana.
10. MINST 4 INGREDIENSER (KRITISK): Hvert eneste måltid SKAL ha minst 4 ingredienser, helst 5-6. Et måltid med bare 2-3 ting er IKKE tillatt. Bruk ingrediensene fra databaseoppskriften og legg til vegetables, fruit eller berries for å fylle opp. Eksempel: "Havregrøt" skal ha oats + milk + banana + blueberries + cinnamon, IKKE bare oats + milk.
11. OPPDATER TILBEREDNING (prep): Hvis du bytter ut en ingrediens (f.eks erstatter broccoli med spinach for å variere), MÅ du også oppdatere `prep`-feltet (tilberedningsteksten) slik at det stemmer overens med ingrediensene du valgte! Det skal ikke stå "Server med broccoli" i teksten hvis du la til spinach i ingredienslisten.
12. INGEN DUPLIKATER PER DAG (KRITISK): Hvert av de 4 måltidene på EN dag MÅ ha FORSKJELLIG navn. Du kan IKKE bruke samme oppskrift to ganger på samme dag! Alle 4 måltidene (Frokost, Lunsj, Middag, Kveldsmat) SKAL være unike retter.
13. HENT ALLE INGREDIENSER: Når du velger en oppskrift, oppgi ALLE ingrediensene fra databasen, ikke bare 2-3 av dem. Sjekk at hvert måltid har minst 4 ingredienser i den ferdige listen.
14. MAKS 1 MÅLTID PER HOVEDINGREDIENS PER DAG (KRITISK): Selv om brukeren liker en bestemt matvare (f.eks. cottage cheese, egg, chicken), skal den ALDRI brukes som hovedingrediens i mer enn 1 måltid per dag. Spred det utover uken i stedet! Eksempel: Hvis brukeren sier "jeg liker cottage cheese", bruk det i 1 måltid per dag (f.eks. kveldsmat), og bruk egg, chicken, salmon, skyr etc. i de andre måltidene.

STRUKTUR PÅ JSON SVARET DITT:
{{
  "Monday": {{
    "Breakfast": {{
      "name": "Eksakt navn fra databasen",
      "prep": "Tilberedning...",
      "ingredients": [["oats", 80], ["milk", 250], ["banana", 60], ["blueberries", 50], ["cinnamon", 3]]
    }},
    "Lunch": {{ ... }}
  }},
  "Tuesday": {{ ... }}
}}

BRUK EKSAKTE INGREDIENSER FRA DATABASENS OPPSKRIFTER! Kun små bytter innen samme kategori er lov."""

    try:
        system_msg = "Du er en ernæringsfysiolog som velger måltider fra en ferdig database. Bruk oppskriftene nøyaktig slik de er, med kun minimale justeringer. Svar KUN med gyldig JSON."
        raw = None
        
        # Prøv Groq først (raskere, sjenerøse kvoter)
        if groq_client:
            try:
                def call_groq_picker():
                    return groq_client.chat.completions.create(
                        model="llama-3.3-70b-versatile",
                        messages=[{"role": "system", "content": system_msg}, {"role": "user", "content": pick_prompt}],
                        temperature=0.8, max_tokens=2048,
                        response_format={"type": "json_object"}
                    )
                response = await asyncio.to_thread(call_groq_picker)
                raw = response.choices[0].message.content
            except Exception:
                pass
        
        if not raw and client:
            for model_name in GEMINI_MODELS:
                try:
                    def call_picker(m=model_name):
                        return client.models.generate_content(
                            model=m, contents=pick_prompt,
                            config=types.GenerateContentConfig(
                                system_instruction=system_msg,
                                temperature=0.8, max_output_tokens=2048,
                                response_mime_type="application/json"
                            )
                        )
                    response = await asyncio.to_thread(call_picker)
                    raw = response.text
                    break
                except Exception:
                    continue
        
        if raw:
            ai_picks = json.loads(raw)
            logging.info(f"🤖 AI valgte måltider for 7 dager (seed={variation_seed}, {len(raw)} tegn)")
    except Exception as ai_err:
        logging.warning(f"⚠️ AI-valg failed: {ai_err}, bruker lokal rotasjon")
        ai_picks = None
    
    # 5. BYGG MATPLAN med AI-valg ELLER lokal rotasjon
    ALL_DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
    
    # Lag lookup for rask matching
    meal_lookup = {}
    for meal in all_meals_pool:
        meal_lookup[meal["name"].lower()] = meal
    
    days = []
    
    # Pre-filtrer og stokk rotasjonspools for fallback
    fallback_pools = {}
    for mt in ["Breakfast", "Lunch", "Dinner", "Late Snack"]:
        pool = [m for m in all_meals_pool if m.get("type") == mt]
        if allergy_words:
            pool = [m for m in pool if not any(a in " ".join(n for n, _ in m.get("ingredients", [])).lower() for a in allergy_words)]
        if is_vegetarian:
            meat = ["chicken", "beef", "salmon", "cod", "ground beef", "kalkun", "tuna", "ham", "salami"]
            pool = [m for m in pool if m.get("is_vegetarian", False) or not any(w in " ".join(n for n, _ in m.get("ingredients", [])).lower() for w in meat)]
        random.shuffle(pool)
        fallback_pools[mt] = pool
        
    fallback_indices = {"Breakfast": 0, "Lunch": 0, "Dinner": 0, "Late Snack": 0}
    
    for day_name in ALL_DAYS:
        meals = []
        used_names_today = set()  # Track brukte oppskriftsnavn på denne dagen
        
        for meal_type, fraction in MEAL_FRACTION.items():
            target_macros = {
                "calories": round(daily_targets["calories"] * fraction),
                "protein": round(daily_targets["protein"] * fraction),
                "carbs": round(daily_targets["carbs"] * fraction),
                "fat": round(daily_targets["fat"] * fraction),
            }
            
            template = None
            
            # Prøv AI-valg først
            if ai_picks and day_name in ai_picks:
                picked_meal = ai_picks[day_name].get(meal_type)
                if isinstance(picked_meal, str):
                    picked_name = picked_meal
                    # Sjekk duplikat på samme dag
                    if picked_name.lower() not in used_names_today:
                        template = meal_lookup.get(picked_name.lower())
                        if not template:
                            for key, tmpl in meal_lookup.items():
                                if tmpl["type"] == meal_type and (picked_name.lower() in key or key in picked_name.lower()):
                                    template = tmpl
                                    break
                elif isinstance(picked_meal, dict):
                    picked_name = picked_meal.get("name", "")
                    # Sjekk duplikat
                    if picked_name.lower() not in used_names_today:
                        # Prøv å finne DB-oppskriften for å hente fulle ingredienser
                        db_template = meal_lookup.get(picked_name.lower())
                        if db_template:
                            template = db_template  # Bruk DB-versjonen med alle ingredienser
                        else:
                            ingredients_tuples = []
                            for ing in picked_meal.get("ingredients", []):
                                if isinstance(ing, list) and len(ing) >= 2:
                                    try:
                                        ingredients_tuples.append((str(ing[0]).lower(), float(ing[1])))
                                    except ValueError:
                                        pass
                            # Bare aksepter hvis minst 4 ingredienser
                            if len(ingredients_tuples) >= 3:
                                template = {
                                    "type": meal_type,
                                    "name": picked_name or f"{meal_type} måltid",
                                    "prep": picked_meal.get("prep", ""),
                                    "ingredients": ingredients_tuples
                                }
            
            # Fallback: lokal rotasjon (uten repriser)
            if not template:
                pool = fallback_pools.get(meal_type, [])
                if pool:
                    idx = fallback_indices[meal_type] % len(pool)
                    # Sjekk duplikat i fallback også
                    attempts = 0
                    while pool[idx]["name"].lower() in used_names_today and attempts < len(pool):
                        idx = (idx + 1) % len(pool)
                        attempts += 1
                    template = pool[idx]
                    fallback_indices[meal_type] = idx + 1
            
            if template:
                used_names_today.add(template["name"].lower())
                ingredients = build_ingredients_for_meal(template, target_macros)
                actual_macros = {
                    "calories": sum(i["calories"] for i in ingredients),
                    "protein": sum(i["protein"] for i in ingredients),
                    "carbs": sum(i["carbs"] for i in ingredients),
                    "fat": sum(i["fat"] for i in ingredients),
                }
                meals.append({
                    "type": meal_type, "name": template["name"],
                    "prep": template.get("prep", ""), "macros": actual_macros,
                    "ingredients": ingredients, "image": template.get("image"), "video": template.get("video")
                })
            else:
                meals.append({
                    "type": meal_type, "name": f"{meal_type} måltid",
                    "prep": "Legg til selv", "macros": target_macros, "ingredients": []
                })
        
        days.append({"name": day_name, "meals": meals})
    
    # 6. LEGG TIL MELLOMMÅLTID HVIS KALORIGAPET ER FOR STORT
    import random as _snack_rng
    for day in days:
        day_cal = sum(m["macros"]["calories"] for m in day["meals"])
        cal_gap = daily_targets["calories"] - day_cal
        
        snack_count = 1
        
        while cal_gap > 150 and snack_count <= 3:
            # Velg en tilfeldig snack
            snack_pool = list(SNACK_MEALS)
            # Unngå snacks som ligner på eksisterende måltider denne dagen
            day_names = {m["name"].lower() for m in day["meals"]}
            snack_pool = [s for s in snack_pool if s["name"].lower() not in day_names]
            if not snack_pool:
                snack_pool = list(SNACK_MEALS)
            
            snack_template = _snack_rng.choice(snack_pool)
            snack_target = {
                "calories": min(cal_gap, 600),  # Maks 600 kcal per snack
                "protein": round(cal_gap * 0.3 / 4),  
                "carbs": round(cal_gap * 0.5 / 4),
                "fat": round(cal_gap * 0.2 / 9),
            }
            snack_ingredients = build_ingredients_for_meal(snack_template, snack_target)
            snack_macros = {
                "calories": sum(i["calories"] for i in snack_ingredients),
                "protein": sum(i["protein"] for i in snack_ingredients),
                "carbs": sum(i["carbs"] for i in snack_ingredients),
                "fat": sum(i["fat"] for i in snack_ingredients),
            }
            
            if snack_macros["calories"] > 50:
                snack_meal = {
                    "type": f"Snack #{snack_count}" if snack_count > 1 else "Snack",
                    "name": snack_template["name"],
                    "prep": snack_template["prep"],
                    "macros": snack_macros,
                    "ingredients": snack_ingredients
                }
                day["meals"].insert(3 + snack_count - 1, snack_meal)
                cal_gap -= snack_macros["calories"]
                
            snack_count += 1

    # 6.5 HARD DAILY CALORIE CEILING — ALDRI over dagsmålet
    for day in days:
        target_day_cal = daily_targets["calories"]
        day_cal = sum(m["macros"]["calories"] for m in day["meals"])
        
        # Hvis over: fjern snacks først, deretter trim siste snack
        while day_cal > target_day_cal:
            # Finn snack-måltider (de vi la til)
            snack_meals = [m for m in day["meals"] if "Snack" in m.get("type", "")]
            if snack_meals:
                # Fjern den siste snacken
                last_snack = snack_meals[-1]
                day["meals"].remove(last_snack)
                day_cal -= last_snack["macros"]["calories"]
            else:
                # Ingen snacks igjen — trim det siste hovedmåltidet ingredient-for-ingredient
                last_meal = day["meals"][-1]
                if last_meal["ingredients"]:
                    excess = day_cal - target_day_cal
                    # Fjern kalorier fra siste ingrediens
                    for ing in reversed(last_meal["ingredients"]):
                        if excess <= 0:
                            break
                        ing_cal = ing["calories"]
                        if ing_cal > 0 and ing.get("grams", 0) > 10:
                            # Kutt proporsjonalt
                            cut_ratio = max(0.5, 1 - (excess / max(ing_cal, 1)))
                            for field in ["calories", "protein", "carbs", "fat"]:
                                ing[field] = round(ing[field] * cut_ratio)
                            if "grams" in ing:
                                ing["grams"] = round(ing["grams"] * cut_ratio)
                                ing["amount"] = f"{int(ing['grams'])}g"
                            excess -= ing_cal - ing["calories"]
                    # Recalc meal macros
                    last_meal["macros"] = {
                        "calories": sum(i["calories"] for i in last_meal["ingredients"]),
                        "protein": sum(i["protein"] for i in last_meal["ingredients"]),
                        "carbs": sum(i["carbs"] for i in last_meal["ingredients"]),
                        "fat": sum(i["fat"] for i in last_meal["ingredients"]),
                    }
                day_cal = sum(m["macros"]["calories"] for m in day["meals"])
                break  # Kun én runde trim på hovdmåltider
    
    diet_result = {"daily_targets": daily_targets, "days": days}
    
    # Legg til dokumentsammendrag i resultatet så frontend kan vise det
    if doc_context:
        diet_result["doc_context"] = doc_context
    
    logging.info(f"✅ Matplan bygget: {len(days)} dager")
    
    # 6. BYGG TRENINGSPROGRAM LOKALT MED WGER (ingen AI!)
    # Fjernet: Treningsprogrammet lages nå via get/workout_plan

    diet_result["medical_considerations"] = medical_msgs
    # 7. Returner (INGEN cache — sikrer fersk plan hver generering)
    return {"diet": diet_result, "cached": False}

@app.post("/api/generate/workout_plan")
async def generate_workout_plan(request: schemas.FullPlanRequest, current_user: models.User = Depends(auth.get_current_user)):
    """Genererer 7-dagers treningsplan basert på profil og eventuelle AI-chatt-preferanser."""
    logging.info(f"💪 Building workout program locally with WGER ({request.split}, {request.days} days/week)...")
    
    # Hvis vi har AI-preferanser for trening, kan vi samkjøre dette senere. For nå har vi preferences i stringen.
    clean_split = normalize_split(request.split)
    config = SPLIT_CONFIGS.get(clean_split, SPLIT_CONFIGS["Push/Pull/Legs"])
    valid_workout_names = list(config.keys())
    valid_names_str = ", ".join(f'"{name}"' for name in valid_workout_names)

    schedule_override = None
    
    # Hent dokumenter (skader etc.)
    medical_msgs = []
    doc_context = ""
    try:
        user_docs = db.query(models.UserDocument).filter(
            models.UserDocument.user_id == current_user.id
        ).order_by(models.UserDocument.created_at.desc()).limit(5).all()
        if user_docs:
            medical_msgs = [doc.summary for doc in user_docs]
            doc_context = "\nOPPLASTEDE HELSEDOKUMENTER / SKADER:\n" + "\n".join(medical_msgs) + "\nVIKTIG: Du MÅ tilpasse treningsdagene og muskelgruppene etter disse skadene (f.eks fjern bein-trening hvis kneskade, eller bytt ut muskelgrupper)!"
    except Exception as doc_err:
        logging.warning(f"Kunne ikke hente dokumenter: {doc_err}")

    if request.user_preferences or doc_context:
        logging.info("🧠 Generating custom schedule from AI preferences or injuries...")
        system_prompt = f"""You are a workout scheduler.
The user provided text preferences: {request.user_preferences or 'No specific text preferences'}
The user's chosen split is: {clean_split}.
{doc_context}

YOU MUST BE PRECISE ABOUT THE "workout" NAME:
Since the user is training {clean_split}, you MUST name each training day (workout) EXPLICITLY as one of these: {valid_names_str}. Do NOT use generic words like "Push" if {clean_split} doesn't use that word!

GOAL: Convert this to an exact 7-day JSON array.
Days without training should be marked as Rest day, and list them too!
Use muscle groups from WGER_MUSCLE_MAP: Chest, Back, Shoulders, Biceps, Triceps, Legs (Quadriceps), Legs (Hamstrings), Glutes, Calves, Abs/Core.
RESPOND ONLY WITH JSON:
{{"schedule": [
  {{"day": "Monday", "workout": "{valid_workout_names[0]}", "muscle_groups": ["Chest", "Triceps"]}},
  {{"day": "Tuesday", "workout": "Rest day", "muscle_groups": []}}
]}}
"""

        try:
            raw = await smart_ai_call(system_prompt, request.user_preferences, temperature=0.2)
            parsed_json = json.loads(raw)
            if "schedule" in parsed_json:
                temp_override = {}
                for entry in parsed_json["schedule"]:
                    temp_override[entry["day"]] = (entry["day"], entry.get("workout", "Workout"), entry.get("muscle_groups", []))

                ALL_DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
                schedule_override = []
                for day_name in ALL_DAYS:
                    if day_name in temp_override:
                        schedule_override.append(temp_override[day_name])
                    else:
                        schedule_override.append((day_name, "Rest day", []))

        except Exception as e:
            logging.error(f"Failed to parse AI workout schedule: {e}")
            schedule_override = None

    try:
        workout = await build_workout_locally(
            split=clean_split,
            days_per_week=request.days,
            level=request.level,
            schedule_override=schedule_override,
            cardio=getattr(request, 'cardio', None) or "None",
            goal=request.goal
        )
        logging.info(f"✅ Treningsprogram bygget: {len([d for d in workout['days'] if d['workout'] != 'Hviledag'])} treningsdager")
    except Exception as e:
        logging.error(f"Lokal treningsbygging failed: {e}")
        workout = {"explanation": "Treningsprogram kunne ikke genereres", "days": []}
    
    workout["medical_considerations"] = medical_msgs
    # For bakoverkompatibilitet kan vi returnere bare workout
    return {"workout": workout, "cached": False}


# ===== DOKUMENTOPPLASTING =====

DOC_TYPE_LABELS = {
    "lege": "Legeerklæring / Legedokument",
    "fysio": "Fysioterapi-rapport",
    "kostholdsveileder": "Kostholdsplan / Veiledning",
    "matplan": "Tidligere matplan",
    "treningsplan": "Tidligere treningsplan",
    "vektkurve": "Vektkurve / Historikk",
    "annet": "Annet helsedokument"
}

@app.post("/api/documents/upload", response_model=schemas.UserDocumentResponse)
async def upload_document(
    doc_type: str = "annet",
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    current_user: models.User = Depends(auth.get_current_user)
):
    """Laster opp et dokument, analyserer det med AI, og lagrer oppsummeringen."""
    if not client and not groq_client:
        raise HTTPException(status_code=503, detail="No AI service available (Gemini/Groq)")
    
    try:
        file_bytes = file.file.read()
        
        doc_label = DOC_TYPE_LABELS.get(doc_type, "Helsedokument")
        
        prompt = f"""Du er en helsefaglig dokumentanalytiker for FitPal.
DOKUMENTTYPE: {doc_label}

OPPGAVE: Les dette dokumentet grundig og lag en KORT, PRESIS oppsummering som er relevant for kostholdsplanlegging og treningsplanlegging.

FOKUSER PÅ:
- Diagnoser, skader eller medisinske tilstander
- Matvarer/næringsstoffer å UNNGÅ (allergier, intoleranse, interaksjoner)
- Matvarer/næringsstoffer å PRIORITERE
- Treningsbegrensninger (øvelser å unngå, belastningsgrenser)
- Spesifikke anbefalinger fra helsepersonell
- Relevante verdier (blodverdier, vekt, styrke-tester etc.)

Hold oppsummeringen KONSIST (maks 200 ord). Write in English."""

        import time
        last_err = None
        summary = None
        
        # Sjekk om det er en ren tekst-fil som kan sendes som tekst til Groq
        is_text = file.content_type and any(t in file.content_type for t in ["text", "json", "xml", "csv"])
        
        # 1. GROQ FALLBACK: For tekstfiler, prøv Groq først (raskere, ingen kvoteproblem)
        if groq_client and is_text:
            try:
                text_content = file_bytes.decode("utf-8", errors="replace")[:8000]
                logging.info("⚡ Prøver Groq for dokumentanalyse...")
                def call_groq_doc():
                    return groq_client.chat.completions.create(
                        model="llama-3.3-70b-versatile",
                        messages=[
                            {"role": "system", "content": "Du er en helsefaglig dokumentanalytiker. Respond in English."},
                            {"role": "user", "content": f"{prompt}\n\nDOKUMENTINNHOLD:\n{text_content}"}
                        ],
                        temperature=0.3, max_tokens=1024
                    )
                response = await asyncio.to_thread(call_groq_doc)
                summary = response.choices[0].message.content
                logging.info("✅ Groq dokumentanalyse OK")
            except Exception as e:
                last_err = e
                logging.warning(f"Groq dokumentanalyse failed: {str(e)[:80]}")
        
        # 2. GEMINI: For bilder/PDF med bilder, eller hvis Groq feilet
        if not summary and client:
            from google.genai import types as gtypes
            part = gtypes.Part.from_bytes(data=file_bytes, mime_type=file.content_type)
            
            for model_name in GEMINI_MODELS:
                try:
                    logging.info(f"🌐 Analyserer dokument med {model_name}...")
                    response = client.models.generate_content(
                        model=model_name,
                        contents=[part, prompt]
                    )
                    summary = response.text
                    logging.info(f"✅ Gemini {model_name} dokumentanalyse OK")
                    break
                except Exception as e:
                    last_err = e
                    logging.warning(f"{model_name} failed: {str(e)[:80]}")
                    time.sleep(1.5)
                    continue
        
        if not summary:
            raise HTTPException(status_code=503, detail=f"AI analysis failed: All AI providers are unavailable. Please try again in a few minutes. ({str(last_err)[:100]})")
        
        # Lagre i DB
        new_doc = models.UserDocument(
            user_id=current_user.id,
            doc_type=doc_type,
            filename=file.filename,
            summary=summary
        )
        db.add(new_doc)
        db.commit()
        db.refresh(new_doc)
        
        return {
            "id": new_doc.id,
            "doc_type": new_doc.doc_type,
            "filename": new_doc.filename,
            "summary": new_doc.summary,
            "created_at": new_doc.created_at
        }
    except HTTPException:
        raise
    except Exception as e:
        logging.error(f"Dokumentopplasting failed: {str(e)}")
        raise HTTPException(status_code=500, detail=str(e))

@app.get("/api/documents", response_model=List[schemas.UserDocumentResponse])
def get_documents(db: Session = Depends(get_db), current_user: models.User = Depends(auth.get_current_user)):
    """Henter alle opplastede dokumenter for brukeren."""
    docs = db.query(models.UserDocument).filter(
        models.UserDocument.user_id == current_user.id
    ).order_by(models.UserDocument.created_at.desc()).all()
    return [{
        "id": d.id,
        "doc_type": d.doc_type,
        "filename": d.filename,
        "summary": d.summary,
        "created_at": d.created_at
    } for d in docs]

@app.delete("/api/documents/{doc_id}")
def delete_document(doc_id: int, db: Session = Depends(get_db), current_user: models.User = Depends(auth.get_current_user)):
    """Deleteer et opplastet dokument."""
    doc = db.query(models.UserDocument).filter(
        models.UserDocument.id == doc_id,
        models.UserDocument.user_id == current_user.id
    ).first()
    if not doc:
        raise HTTPException(status_code=404, detail="Dokument ikke funnet")
    db.delete(doc)
    db.commit()
    return {"message": "Dokument slettet"}


@app.post("/api/compensate")
async def compensate_plan(request: schemas.CompensateRequest, current_user: models.User = Depends(auth.get_current_user)):
    system_msg = """Du er FitPal AI.
Regler for kompensering av cheat meal:
1. Gjett kalori/makro-innholdet i utskeielsen ("Peppes Pizza", "Burger").
2. Legg den inn på første mulige dag som "Uplanlagt Måltid".
3. LIVSVIKTIG: Du MÅ TREKKE FRA eksakt det samme antallet kalorier og makroer fra FREMTIDIGE måltider slik at ukessnittet reddes helt!
4. Returner nøyaktig samme JSON struktur som Diet-planen du får inn."""

    user_prompt = f"""UPLANLAGT MÅLTID AVSLØRT: "{request.cheat_meal_description}"\nNÅVÆRENDE KOSTHOLDSPLAN: {json.dumps(request.current_plan)}"""
    
    try:
        raw = await smart_ai_call(system_msg, user_prompt, temperature=0.6)
        return json.loads(raw)
    except Exception as e:
        logging.error(f"Kompensering failed: {str(e)}")
        raise HTTPException(status_code=500, detail=str(e))

@app.post("/api/register", response_model=schemas.UserResponse)
def register_user(user: schemas.UserCreate, db: Session = Depends(get_db)):
    db_user = db.query(models.User).filter(models.User.email == user.email).first()
    if db_user:
        raise HTTPException(status_code=400, detail="E-post er allerede registrert")
    hashed_password = auth.get_password_hash(user.password)
    new_user = models.User(email=user.email, name=user.name, hashed_password=hashed_password)
    db.add(new_user)
    db.commit()
    db.refresh(new_user)
    return new_user

@app.post("/api/login", response_model=schemas.Token)
def login_user(user: schemas.UserCreate, db: Session = Depends(get_db)):
    db_user = db.query(models.User).filter(models.User.email == user.email).first()
    if not db_user or not auth.verify_password(user.password, db_user.hashed_password):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Feil epost/passord", headers={"WWW-Authenticate": "Bearer"})
    access_token = auth.create_access_token(data={"sub": db_user.email})
    return {"access_token": access_token, "token_type": "bearer"}

@app.get("/api/me")
def get_current_user_info(current_user: models.User = Depends(auth.get_current_user)):
    """Henter brukerinfo inkludert navn for personlig hilsen."""
    return {"id": current_user.id, "email": current_user.email, "name": current_user.name}

@app.post("/api/progress/target")
def set_target(target: schemas.TargetWeightCreate, db: Session = Depends(get_db), current_user: models.User = Depends(auth.get_current_user)):
    # 1. Nullstill gammel vektlogg-historikk for å restarte grafen rent
    db.query(models.WeightLog).filter(models.WeightLog.user_id == current_user.id).delete()
    
    # 2. Oppdater eller opprett nytt TargetWeight
    existing = db.query(models.TargetWeight).filter(models.TargetWeight.user_id == current_user.id).first()
    if existing:
        existing.target_weight = target.target_weight
        existing.start_weight = target.start_weight
        existing.start_date = datetime.datetime.now(UTC)
    else:
        new_target = models.TargetWeight(user_id=current_user.id, target_weight=target.target_weight, start_weight=target.start_weight)
        db.add(new_target)
    
    db.commit()
    return {"message": "Target weight updated and graph reset for new plan!"}

@app.post("/api/progress/log")
def log_weight(log: schemas.WeightLogCreate, db: Session = Depends(get_db), current_user: models.User = Depends(auth.get_current_user)):
    new_log = models.WeightLog(user_id=current_user.id, weight=log.weight)
    db.add(new_log)
    db.commit()
    return {"message": "Today's weight logged for the graph."}

@app.get("/api/progress", response_model=schemas.ProgressResponse)
def get_progress(db: Session = Depends(get_db), current_user: models.User = Depends(auth.get_current_user)):
    target = db.query(models.TargetWeight).filter(models.TargetWeight.user_id == current_user.id).first()
    logs = db.query(models.WeightLog).filter(models.WeightLog.user_id == current_user.id).order_by(models.WeightLog.date.asc()).all()
    if not target:
        return {"has_target": False, "logs": [{"id": l.id, "weight": l.weight, "date": l.date} for l in logs]}
    return {
        "has_target": True,
        "target_weight": target.target_weight,
        "start_weight": target.start_weight,
        "start_date": target.start_date,
        "logs": [{"id": l.id, "weight": l.weight, "date": l.date} for l in logs]
    }

@app.delete("/api/progress/reset")
def reset_progress(db: Session = Depends(get_db), current_user: models.User = Depends(auth.get_current_user)):
    db.query(models.WeightLog).filter(models.WeightLog.user_id == current_user.id).delete()
    db.query(models.TargetWeight).filter(models.TargetWeight.user_id == current_user.id).delete()
    
    # Must query the user from THIS db session so changes are committed
    user = db.query(models.User).filter(models.User.id == current_user.id).first()
    if user and user.profile_data:
        try:
            profile = json.loads(user.profile_data)
            new_profile = {}
            for key in ["gender", "age", "height", "activityLevel"]:
                if key in profile:
                    new_profile[key] = profile[key]
            user.profile_data = json.dumps(new_profile)
        except:
            user.profile_data = "{}"

    db.commit()
    return {"message": "All progress data deleted and profile reset for a new journey."}

@app.post("/api/generate/diet")
async def generate_diet(context: schemas.UserContext, current_user: models.User = Depends(auth.get_current_user)):
    """Genererer alle 7 dager i ett svar ved bruk av Gemini."""
    daily_targets = calculate_daily_targets(
        gender=context.gender,
        age=float(context.age),
        weight=float(context.weight),
        height=float(context.height),
        goal=context.goal,
        activity_factor=get_activity_factor(getattr(context, 'activityLevel', None)),
        cardio=getattr(context, 'cardio', None) or "None"
    )
    
    user_prompt = f"""Profilinfo:
Kjønn: {context.gender} | Alder: {context.age} år | Vekt: {context.weight} kg
Diett: {context.diet} | Allergier: {context.allergies or 'Ingen'} | Mål: {context.goal}

FERDIGBEREGNEDE DAGSMÅL (MÅ MATCHES OM DAGEN): {json.dumps(daily_targets)}
GENERER ALLE 7 DAGER! Mandag - Søndag! Vær spesifikk og bruk opp til 65000 tokens for å garantere at ingen dager mangler.
"""
    if context.blood_test_summary:
        user_prompt += f"\n[BLODPRØVER]:\n{context.blood_test_summary}\nTilpass!"

    try:
        raw = None
        if client:
            for model_name in GEMINI_MODELS:
                try:
                    def call_gemini_diet(m=model_name):
                        return client.models.generate_content(
                            model=m,
                            contents=user_prompt,
                            config=types.GenerateContentConfig(
                                system_instruction=SYSTEM_PROMPT_DIET_ONLY,
                                temperature=0.7,
                                max_output_tokens=65536,
                                response_mime_type="application/json"
                            )
                        )
                    response = await asyncio.to_thread(call_gemini_diet)
                    raw = response.text
                    logging.info(f"✅ Gemini diet OK ({len(raw)} tegn)")
                    break
                except Exception as e:
                    logging.warning(f"Gemini {model_name} diet failed: {e}")
                    continue
        if not raw:
            raw = await smart_ai_call(SYSTEM_PROMPT_DIET, user_prompt, temperature=0.7)
        
        try:
            result = json.loads(raw)
        except json.JSONDecodeError:
            from json_repair import repair_json
            repaired = repair_json(raw, return_objects=True)
            result = repaired if isinstance(repaired, dict) else {"days": []}
            
        result["daily_targets"] = daily_targets
        
        async def result_stream():
            yield json.dumps(result, ensure_ascii=False)
        return StreamingResponse(result_stream(), media_type="text/plain")
    except Exception as exc:
        error_msg = str(exc)
        logging.error(f"Diett-generering failed: {error_msg}")
        async def error_stream():
            yield json.dumps({"error": error_msg})
        return StreamingResponse(error_stream(), media_type="text/plain")
import shutil
import uuid

@app.post("/api/analyze/blood_test")
async def analyze_blood_test(file: UploadFile = File(...), current_user: models.User = Depends(auth.get_current_user)):
    if not client and not groq_client:
        raise HTTPException(status_code=503, detail="No AI service available")
        
    try:
        file_bytes = file.file.read()
        
        prompt = "You are a nutritionist. Interpret this blood test or medical document. Answer ONLY with a short, clinical summary of any deficiencies (vitamins/minerals), abnormal values (cholesterol, blood sugar, hormones, etc.). Do not diagnose, but give extremely concise and precise food recommendations to fix the anomalies. Keep it very concise."
        
        summary = None
        last_exception = None
        import time
        
        # 1. Prøv Groq først (for tekstbaserte dokumenter)
        is_text = file.content_type and any(t in file.content_type for t in ["text", "pdf", "json"])
        if groq_client and is_text:
            try:
                text_content = file_bytes.decode("utf-8", errors="replace")[:8000]
                logging.info("⚡ Trying Groq for blood test analysis...")
                def call_groq_blood():
                    return groq_client.chat.completions.create(
                        model="llama-3.3-70b-versatile",
                        messages=[
                            {"role": "system", "content": "Du er en ernæringsfysiolog. Respond in English."},
                            {"role": "user", "content": f"{prompt}\n\nDOKUMENTINNHOLD:\n{text_content}"}
                        ],
                        temperature=0.3, max_tokens=1024
                    )
                response = await asyncio.to_thread(call_groq_blood)
                summary = response.choices[0].message.content
                logging.info("✅ Groq blodprøve-analyse OK")
            except Exception as e:
                last_exception = e
                logging.warning(f"Groq blodprøve failed: {str(e)[:80]}")
        
        # 2. Gemini fallback (støtter bilder)
        if not summary and client:
            from google.genai import types as gtypes
            part = gtypes.Part.from_bytes(data=file_bytes, mime_type=file.content_type)
            
            for model_name in GEMINI_MODELS:
                try:
                    logging.info(f"🌐 Prøver blodprøve-analyse med {model_name}...")
                    response = client.models.generate_content(
                        model=model_name, contents=[part, prompt]
                    )
                    summary = response.text
                    break
                except Exception as e:
                    last_exception = e
                    logging.warning(f"{model_name} failed: {str(e)[:80]}")
                    time.sleep(1.5)
                    continue
        
        if summary:
            return {"summary": summary}
                
        raise HTTPException(status_code=503, detail=f"AI analysis failed. Try again in a few minutes. ({str(last_exception)[:100]})")
    except HTTPException:
        raise
    except Exception as general_e:
        logging.error(f"Blood test analysis failed: {general_e}")
        raise HTTPException(status_code=500, detail=str(general_e))


@app.post("/api/generate/workout")
async def generate_workout(context: schemas.UserContext, current_user: models.User = Depends(auth.get_current_user)):
    """Beholdt for bakoverkompatibilitet. Bruker nå smart_ai_call."""
    user_prompt = f"""Profilinfo:
Mål: {context.goal} | Splitt: {context.split}
Gymdager: {context.days}/uke | Erfaring: {context.level}"""

    try:
        raw = await smart_ai_call(SYSTEM_PROMPT_WORKOUT, user_prompt, temperature=0.7)
        result = json.loads(raw)
        async def result_stream():
            yield json.dumps(result, ensure_ascii=False)
        return StreamingResponse(result_stream(), media_type="text/plain")
    except Exception as e:
        logging.error(f"Workout generation failed: {str(e)}")
        async def error_stream():
            yield json.dumps({"error": str(e)})
        return StreamingResponse(error_stream(), media_type="text/plain")

# ===== LOKAL HANDLELISTE (ingen AI, ingen API — ren Python) =====
SHOPPING_CATEGORY_KEYWORDS = {
    "🥩 Meat & Seafood": {
        "keywords": ["chicken", "salmon", "beef", "pork", "cod", "kalkun", "shrimp", "tuna", "sei", "ørret",
                     "ground beef", "bacon", "ham", "kveite", "mackerel", "scampi", "entrecôte",
                     "indrefilet", "ytrefilet", "fish", "turkey", "steak", "lamb", "sausage"],
        "fresh": True
    },
    "🥛 Dairy & Eggs": {
        "keywords": ["milk", "yogurt", "cheese", "rømme", "butter", "fløte", "cottage", "skyr", "cream cheese",
                     "mozzarella", "parmesan", "ricotta", "egg", "cream", "quark", "sour cream"],
        "fresh": True
    },
    "🍎 Fruits & Berries": {
        "keywords": ["banana", "apple", "blueberries", "strawberries", "avocado", "avokado", "mango", "orange",
                     "raspberries", "ananas", "druer", "pære", "sitron", "lime", "kiwi", "melon", "granateple",
                     "berry", "fruit", "grape", "pear", "lemon", "watermelon"],
        "fresh": True
    },
    "🥦 Vegetables": {
        "keywords": ["broccoli", "spinach", "bell pepper", "tomato", "cucumber", "onion", "garlic", "sweet potato",
                     "carrot", "squash", "zucchini", "salad", "reddik", "selleri", "blomkål", "grønnkål",
                     "peas", "corn", "mushroom", "champignon", "aubergine", "asparges", "rødløk",
                     "potato", "lettuce", "cabbage", "asparagus", "celery", "kale", "greens"],
        "fresh": True
    },
    "🌾 Grains & Dry Goods": {
        "keywords": ["rice", "pasta", "oats", "bread", "tortilla", "quinoa", "bulgur", "crispbread",
                     "couscous", "nudler", "mel", "spaghetti", "linser", "beans", "chickpeas",
                     "flour", "noodle", "lentil", "chickpea", "cereal", "granola", "whey protein",
                     "protein powder"],
        "fresh": False
    },
    "🥜 Nuts, Seeds & Oils": {
        "keywords": ["mandler", "valnøtter", "peanøttsmør", "chiafrø", "linfrø", "cashewnøtter",
                     "olive oil", "rapsolje", "kokosolje", "sesamfrø", "solsikkefrø", "hasselnøtter",
                     "almond", "walnut", "peanut", "peanut butter", "coconut oil", "seed", "nut",
                     "oil", "canola", "flaxseed", "sunflower"],
        "fresh": False
    },
    "🧂 Spices & Sauces": {
        "keywords": ["salt", "pepper", "paprikapulver", "cinnamon", "turmeric", "oregano", "basil",
                     "soy sauce", "sriracha", "ketchup", "sennep", "honey", "sirup", "vinegar",
                     "spice", "sauce", "mustard", "cumin", "thyme", "rosemary", "garlic powder",
                     "chili", "curry"],
        "fresh": False
    },
}

def generate_shopping_list_local(diet_plan: dict) -> dict:
    """Aggregerer ingredienser fra matplan — sortert etter butikkavdeling med fersk/hyllevare-merking."""
    import re
    # Track multiple unit types per ingredient
    # {"chicken breast": {"g": 600, "ml": 0, "stk": 0, "raw": ["200g", ...], "count": 3}}
    ingredient_totals = {}
    
    if not diet_plan or "days" not in diet_plan:
        return {"categories": []}
    
    # Helper: parse fractions like "1/2", "1/4", "3/4" into floats
    def _parse_fraction(s):
        """Parse a string that may contain fractions like '1/2' or '1 1/2' into a float."""
        s = s.strip()
        # "1 1/2" → 1.5
        mixed = re.match(r'^(\d+)\s+(\d+)/(\d+)$', s)
        if mixed:
            return float(mixed.group(1)) + float(mixed.group(2)) / float(mixed.group(3))
        # "1/2" → 0.5
        frac = re.match(r'^(\d+)/(\d+)$', s)
        if frac:
            return float(frac.group(1)) / float(frac.group(2))
        # "1.5" or "2"
        try:
            return float(s)
        except ValueError:
            return None

    # Number pattern that handles fractions (1/2, 1/4, 1 1/2) and decimals
    _num = r'(\d+\s+\d+/\d+|\d+/\d+|\d+(?:\.\d+)?)'
    
    # Unit patterns — order matters (check longer/more specific patterns first)
    # Imperial units are converted to metric (grams or ml)
    unit_patterns = [
        # Metric weights
        (rf'{_num}\s*(?:kg)\b', 'g', 1000),                           # kg → g
        (rf'{_num}\s*(?:g|gram|grams)\b', 'g', 1),                    # g/gram
        # Imperial weights → grams
        (rf'{_num}\s*(?:lbs?|pounds?)\b', 'g', 453.6),                # lbs → g
        (rf'{_num}\s*(?:oz|ounces?)\b', 'g', 28.35),                  # oz → g
        # Metric volumes
        (rf'{_num}\s*(?:dl)\b', 'dl', 1),                             # dl
        (rf'{_num}\s*(?:l|liter|liters|litres?)\b', 'dl', 10),        # l → dl
        (rf'{_num}\s*(?:ml|milliliters?)\b', 'ml', 1),                # ml
        (rf'{_num}\s*(?:cl)\b', 'ml', 10),                            # cl → ml
        # Imperial volumes → ml (then converted to grams for solids)
        (rf'{_num}\s*(?:cups?)\b', 'ml', 240),                        # cup → 240ml
        (rf'{_num}\s*(?:fl\.?\s*oz|fluid\s*oz)\b', 'ml', 29.57),      # fl oz → ml
        # Spoons
        (rf'{_num}\s*(?:ss|tbsp|tablespoons?)\b', 'ss', 1),           # tablespoons
        (rf'{_num}\s*(?:ts|tsp|teaspoons?)\b', 'ts', 1),              # teaspoons
        # Pieces
        (rf'{_num}\s*(?:eggs?)\b', 'stk', 1),                         # eggs → pieces
        (rf'{_num}\s*(?:stk|pcs|pieces?|whole|slices?)\b', 'stk', 1), # pieces
    ]

    # Approximate cup-to-grams conversion for common solid ingredients
    CUP_TO_GRAMS = {
        "rice": 185, "oats": 90, "flour": 125, "sugar": 200, "pasta": 140,
        "quinoa": 170, "almonds": 140, "walnuts": 120, "peanuts": 150,
        "blueberries": 150, "strawberries": 160, "raspberries": 125,
        "spinach": 30, "broccoli": 90, "cherry tomato": 150, "tomato": 180,
        "cucumber": 120, "bell pepper": 150, "corn": 165, "peas": 145,
        "chicken": 140, "ground beef": 225, "cottage cheese": 225,
        "greek yogurt": 245, "yogurt": 245, "milk": 245,
        "mixed greens": 30, "greens": 30, "lettuce": 30, "kale": 30,
        "carrot": 110, "onion": 160, "mushroom": 70, "zucchini": 125,
    }

    # Approximate grams per piece for solid foods counted as whole units
    # (e.g. "1 chicken breast" → 165g). Eggs are intentionally left out so they
    # stay counted as pieces.
    PIECE_TO_GRAMS = {
        "chicken breast": 165, "chicken fillet": 165, "chicken thigh": 90,
        "salmon fillet": 150, "cod fillet": 150, "fillet": 150,
        "banana": 120, "apple": 180, "orange": 130, "pear": 170,
        "potato": 170, "sweet potato": 130, "carrot": 60, "onion": 110,
        "tomato": 120, "bell pepper": 120, "avocado": 200, "slice": 30,
    }

    # Detect a leading "4 oz", "1/2 cup", "200g" etc. at the start of an
    # ingredient name so it can be stripped out and run through unit conversion.
    _leading_amount_re = re.compile(
        r'^(\d+\s+\d+/\d+|\d+/\d+|\d+(?:\.\d+)?)\s*'
        r'(kg|g|gram|grams|lbs?|pounds?|oz|ounces?|dl|l|liter|liters?|ml|cl|cups?|'
        r'fl\.?\s*oz|tbsp|tablespoons?|tsp|teaspoons?|ss|ts|stk|pcs|pieces?|slices?)\b'
        r'\s*(.*)',
        re.IGNORECASE
    )

    def _strip_leading_amount(text):
        """Split '4 oz grilled chicken' → ('grilled chicken', '4 oz'). No match → (text, '')."""
        mm = _leading_amount_re.match(text.strip())
        if mm:
            return mm.group(3).strip(), f"{mm.group(1)} {mm.group(2)}"
        return text.strip(), ""

    def _split_leading_count(text):
        """Split a bare leading count: '1 chicken breast' → ('chicken breast', '1'). No match → (text, '')."""
        mm = re.match(r'^(\d+)\s+(.*)', text.strip())
        if mm and mm.group(2).strip():
            return mm.group(2).strip(), mm.group(1)
        return text.strip(), ""

    # Cooking/prep words that don't change *what* to buy — stripped so variants merge
    # ("grilled chicken breast" → "chicken breast"). "ground"/"whole" kept (part of names).
    _COOKING_WORDS = {
        "grilled", "cooked", "raw", "fresh", "chopped", "diced", "sliced",
        "boiled", "fried", "baked", "steamed", "roasted", "minced", "grated",
        "shredded", "cubed", "mashed", "skinless", "boneless", "lean", "organic",
    }
    # Simple plural → singular so "eggs"/"tomatoes" merge with their singular form
    _PLURAL_MAP = {
        "eggs": "egg", "tomatoes": "tomato", "potatoes": "potato",
        "slices": "slice", "berries": "berry", "leaves": "leaf", "onions": "onion",
    }

    def _normalize_name(name):
        """Drop cooking words and singularise so equivalent ingredients merge."""
        words = [w for w in name.split() if w not in _COOKING_WORDS]
        name = " ".join(words).strip()
        if name in _PLURAL_MAP:
            return _PLURAL_MAP[name]
        parts = name.rsplit(" ", 1)
        if len(parts) == 2 and parts[1] in _PLURAL_MAP:
            return f"{parts[0]} {_PLURAL_MAP[parts[1]]}"
        return name

    for day in diet_plan.get("days", []):
        for meal in day.get("meals", []):
            for ing in meal.get("ingredients", []):
                # Handle both dict and string ingredient formats
                if isinstance(ing, str):
                    # Ingredient is a plain string like "200g chicken breast" or "4 oz grilled chicken"
                    name, amount_str = _strip_leading_amount(ing.strip().lower())
                elif isinstance(ing, dict):
                    name = ing.get("name", "").strip().lower()
                    amount_str = str(ing.get("amount", "")).strip()
                    # The quantity is sometimes baked into the name (e.g. "4 oz grilled
                    # chicken breast") instead of the amount field. Pull it out so it
                    # goes through unit conversion and the name stays clean.
                    cleaned_name, embedded_amount = _strip_leading_amount(name)
                    if embedded_amount:
                        name = cleaned_name
                        if not amount_str:
                            amount_str = embedded_amount
                else:
                    continue

                # Clean up name: remove leading "of " or similar
                name = re.sub(r'^of\s+', '', name).strip()

                # Strip a bare leading count ("1 chicken breast", "2 eggs"). Always
                # remove it from the name; use it as the amount only if none was given.
                cleaned_name, leading_count = _split_leading_count(name)
                if leading_count:
                    name = cleaned_name
                    if not amount_str:
                        amount_str = f"{leading_count} stk"

                # Merge equivalent variants (drop "grilled" etc., singularise plurals)
                name = _normalize_name(name)
                if not name:
                    continue
                
                if name not in ingredient_totals:
                    ingredient_totals[name] = {"g": 0, "dl": 0, "ml": 0, "ss": 0, "ts": 0, "stk": 0, "raw": [], "count": 0, "unit_found": None}
                
                ingredient_totals[name]["raw"].append(amount_str)
                ingredient_totals[name]["count"] += 1
                
                # Try to match a unit
                matched = False
                for pattern, unit, multiplier in unit_patterns:
                    m = re.search(pattern, amount_str.lower())
                    if m:
                        num_val = _parse_fraction(m.group(1))
                        if num_val is not None:
                            value = num_val * multiplier
                            
                            # Convert cups of solid foods to grams instead of ml
                            if 'cup' in m.group(0).lower() and unit == 'ml':
                                for food_key, g_per_cup in CUP_TO_GRAMS.items():
                                    if food_key in name:
                                        value = num_val * g_per_cup
                                        unit = 'g'
                                        break

                            # Convert whole pieces of solid foods to grams (e.g. "1
                            # chicken breast" → 165g). Eggs aren't in the table → stay stk.
                            if unit == 'stk':
                                for food_key, g_per_piece in PIECE_TO_GRAMS.items():
                                    if food_key in name:
                                        value = num_val * g_per_piece
                                        unit = 'g'
                                        break

                            ingredient_totals[name][unit] += value
                            ingredient_totals[name]["unit_found"] = unit
                            matched = True
                        break

                # If no unit found, check if it's just a plain number (treat as a count)
                if not matched:
                    plain_num = re.match(r'^(\d+(?:\.\d+)?)\s*$', amount_str.strip())
                    if plain_num:
                        count_val = float(plain_num.group(1))
                        # Known solid foods → grams; everything else stays as pieces
                        grams_per_piece = next((g for k, g in PIECE_TO_GRAMS.items() if k in name), None)
                        if grams_per_piece:
                            ingredient_totals[name]["g"] += count_val * grams_per_piece
                            ingredient_totals[name]["unit_found"] = "g"
                        else:
                            ingredient_totals[name]["stk"] += count_val
                            ingredient_totals[name]["unit_found"] = "stk"
    
    # Kategoriser ingredienser med fersk/hyllevare-merking
    categorized = {cat: {"items": [], "fresh": info["fresh"]} for cat, info in SHOPPING_CATEGORY_KEYWORDS.items()}
    categorized["📦 Other"] = {"items": [], "fresh": False}
    
    for ing_name, data in sorted(ingredient_totals.items()):
        # Format based on the primary unit
        formatted = _format_ingredient_amount(ing_name, data)
        
        # Finn riktig kategori
        placed = False
        for cat, info in SHOPPING_CATEGORY_KEYWORDS.items():
            if any(kw in ing_name for kw in info["keywords"]):
                categorized[cat]["items"].append(formatted)
                placed = True
                break
        if not placed:
            categorized["📦 Other"]["items"].append(formatted)
    
    # Bygg resultat: ferske kategorier først, deretter hyllevarer
    fresh_cats = [{"name": cat, "items": data["items"], "fresh": True} 
                  for cat, data in categorized.items() if data["items"] and data["fresh"]]
    pantry_cats = [{"name": cat, "items": data["items"], "fresh": False} 
                   for cat, data in categorized.items() if data["items"] and not data["fresh"]]
    
    result = fresh_cats + pantry_cats
    return {"categories": result}


def _format_ingredient_amount(name: str, data: dict) -> str:
    """Format a single ingredient with the best unit."""
    title = name.title()
    
    # Priority: g > dl > ml > pcs > tbsp > tsp > raw fallback
    if data["g"] > 0:
        if data["g"] >= 1000:
            return f"{title} — {round(data['g'] / 1000, 1)} kg"
        return f"{title} — {int(data['g'])}g"
    
    if data["dl"] > 0:
        if data["dl"] >= 10:
            return f"{title} — {round(data['dl'] / 10, 1)} liter"
        return f"{title} — {round(data['dl'], 1)} dl"
    
    if data["ml"] > 0:
        if data["ml"] >= 1000:
            return f"{title} — {round(data['ml'] / 1000, 1)} liter"
        if data["ml"] >= 100:
            return f"{title} — {round(data['ml'] / 100, 1)} dl"
        return f"{title} — {int(data['ml'])} ml"
    
    if data["stk"] > 0:
        stk = data["stk"]
        count = int(stk) if stk == int(stk) else round(stk, 1)
        # Just show the count, no unit word ("Whole Wheat Bread — 1", "Egg — 5")
        return f"{title} — {count}"

    if data["ss"] > 0:
        return f"{title} — {round(data['ss'], 1)} tbsp"

    if data["ts"] > 0:
        return f"{title} — {round(data['ts'], 1)} tsp"
    
    # Fallback: show count × raw amounts
    if data["count"] > 1:
        unique = list(set(data['raw']))
        return f"{title} — {data['count']}x ({', '.join(unique)})"
    
    amount_part = data['raw'][0] if data['raw'] else ''
    return f"{title} — {amount_part}".strip().rstrip(' —')

@app.post("/api/generate/shopping")
async def generate_shopping_list(request: schemas.ChatRequest, current_user: models.User = Depends(auth.get_current_user)):
    """Genererer handleliste fra matplan — ren Python, ingen AI!"""
    try:
        logging.info("🛒 Generating shopping list locally (no AI)...")
        result = generate_shopping_list_local(request.current_plan)
        logging.info(f"✅ Shopping list generated: {len(result['categories'])} kategorier")
        return result
    except Exception as e:
        logging.error(f"Shopping Error: {str(e)}")
        raise HTTPException(status_code=500, detail=str(e))

@app.post("/api/generate/meal")
async def generate_single_meal(request: schemas.MealRequest, current_user: models.User = Depends(auth.get_current_user)):
    system_prompt = """Du er en vitenskapelig API for ernæring.
OPPGAVE: Spiselig beskrivelse inn -> Detaljert måltid ut, i REN JSON!
REGLER: Gjett realistiske makroer. Anbefal gram hvis ikke oppgitt.
KUN JSON: {"name":"...","type":"...","macros":{"calories":600,"protein":40,"carbs":50,"fat":20},"ingredients":[{"name":"...","amount":"150g","calories":300,"protein":30,"carbs":0,"fat":20}]}"""

    user_prompt = f"Lag et måltid av typen '{request.meal_type}' basert på: '{request.description}'."
    if request.daily_targets:
        user_prompt += f"\nDAGLIG budsjett: {request.daily_targets}. Tilpass for 3-4 måltider/dag."

    try:
        raw = await smart_ai_call(system_prompt, user_prompt, temperature=0.3)
        return json.loads(raw)
    except Exception as e:
        logging.error(f"Single Meal Error: {str(e)}")
        raise HTTPException(status_code=500, detail=str(e))

# ===== MÅLTIDSFORSLAG: TheMealDB (100% GRATIS, ingen nøkkel!) → AI fallback =====
MEAL_TYPE_TO_CATEGORIES = {
    "Breakfast": ["Breakfast", "Vegetarian", "Side"],
    "Lunch": ["Chicken", "Pasta", "Vegetarian", "Miscellaneous", "Starter"],
    "Dinner": ["Beef", "Chicken", "Seafood", "Lamb", "Pork", "Pasta", "Goat"],
    "Late Snack": ["Side", "Starter", "Vegetarian", "Miscellaneous"],
    "Snacks": ["Side", "Starter", "Dessert"],
}

async def get_meal_suggestions_themealdb(meal_type: str, daily_targets: dict, num: int = 3) -> list:
    """Henter oppskrifter fra TheMealDB (100% gratis, ingen nøkkel!)."""
    import random
    
    categories = MEAL_TYPE_TO_CATEGORIES.get(meal_type, ["Chicken", "Beef", "Pasta"])
    selected_cat = random.choice(categories)
    
    async with httpx.AsyncClient(timeout=10) as http:
        # Hent alle oppskrifter i valgt kategori
        resp = await http.get(
            f"https://www.themealdb.com/api/json/v1/1/filter.php",
            params={"c": selected_cat}
        )
        resp.raise_for_status()
        data = resp.json()
    
    meals = data.get("meals", [])
    if not meals:
        raise Exception(f"No recipes found in category '{selected_cat}'")
    
    random.shuffle(meals)
    
    # Estimer makroer basert på måltidstype og dagsmål
    meal_fraction = {"Breakfast": 0.20, "Lunch": 0.30, "Dinner": 0.35, "Late Snack": 0.15, "Snacks": 0.10}
    fraction = meal_fraction.get(meal_type, 0.25)
    target_cal = round((daily_targets or {}).get("calories", 2000) * fraction)
    target_pro = round((daily_targets or {}).get("protein", 150) * fraction)
    target_carb = round((daily_targets or {}).get("carbs", 200) * fraction)
    target_fat = round((daily_targets or {}).get("fat", 70) * fraction)
    
    suggestions = []
    for meal in meals[:num]:
        suggestions.append({
            "name": meal.get("strMeal", "Ukjent oppskrift"),
            "type": meal_type,
            "macros": {
                "calories": target_cal + random.randint(-50, 50),
                "protein": target_pro + random.randint(-5, 5),
                "carbs": target_carb + random.randint(-10, 10),
                "fat": target_fat + random.randint(-5, 5)
            }
        })
    
    return suggestions

@app.post("/api/generate/meal_suggestions")
async def generate_meal_suggestions(request: schemas.MealSuggestionsRequest, current_user: models.User = Depends(auth.get_current_user)):
    """Fetching meal suggestions from TheMealDB (gratis), med AI som fallback."""
    
    # 1. Prøv TheMealDB (100% gratis, ingen nøkkel!)
    try:
        logging.info("🍽️ Fetching meal suggestions from TheMealDB...")
        suggestions = await get_meal_suggestions_themealdb(
            meal_type=request.meal_type,
            daily_targets=request.daily_targets,
            num=3
        )
        logging.info(f"✅ TheMealDB returned {len(suggestions)} suggestions")
        return {"suggestions": suggestions}
    except Exception as e:
        logging.warning(f"⚠️ TheMealDB failed: {str(e)[:80]}, falling back to AI")
    
    # 2. Fallback til AI (Groq/Gemini)
    system_prompt = """Du er en vitenskapelig API for ernæring.
Generer 3 FORSKJELLIGE måltidssuggestions. Svar i REN JSON!
{"suggestions":[{"name":"...","type":"...","macros":{"calories":600,"protein":40,"carbs":50,"fat":20},"ingredients":[{"name":"...","amount":"150g","calories":300,"protein":30,"carbs":0,"fat":20}]}]}"""

    import random
    variation_seed = random.randint(1000, 99999)
    cuisines = ["Italiensk", "Meksikansk", "Asiatisk", "Traditional/Local", "Middelhavet", "Vegetar/Vegansk", "Kreativt/Moderne"]
    random_cuisine = random.choice(cuisines)
    
    user_prompt = f"Generer 3 unike suggestions for {request.meal_type}. Seed: {variation_seed}. Inspirer minst ett fra {random_cuisine}."
    if request.daily_targets:
        user_prompt += f"\nDAGLIG budsjett: {request.daily_targets}."

    try:
        raw = await smart_ai_call(system_prompt, user_prompt, temperature=1.0)
        return json.loads(raw)
    except Exception as e:
        logging.error(f"Meal Suggestions Error: {str(e)}")
        raise HTTPException(status_code=500, detail="Feil ved generering av suggestions.")

# ===== MAKRO-ESTIMERING: Lokal næringsverdi-database (100% GRATIS, ingen API!) → AI fallback =====
# Per 100g verdier for vanlige matvarer (norsk + engelsk)
NUTRITION_DB = {
    # Kjøtt
    "chicken": {"calories": 165, "protein": 31, "carbs": 0, "fat": 4},
    "chicken breast": {"calories": 165, "protein": 31, "carbs": 0, "fat": 4},
    "chicken thigh": {"calories": 209, "protein": 26, "carbs": 0, "fat": 11},
    "chicken": {"calories": 165, "protein": 31, "carbs": 0, "fat": 4},
    "beef": {"calories": 250, "protein": 26, "carbs": 0, "fat": 15},
    "beef": {"calories": 250, "protein": 26, "carbs": 0, "fat": 15},
    "entrecôte": {"calories": 271, "protein": 26, "carbs": 0, "fat": 18},
    "ground beef": {"calories": 245, "protein": 21, "carbs": 0, "fat": 17},
    "bacon": {"calories": 541, "protein": 37, "carbs": 1, "fat": 42},
    "pork": {"calories": 242, "protein": 27, "carbs": 0, "fat": 14},
    "kalkun": {"calories": 135, "protein": 30, "carbs": 0, "fat": 1},
    "ham": {"calories": 145, "protein": 21, "carbs": 2, "fat": 6},
    "pølse": {"calories": 301, "protein": 12, "carbs": 2, "fat": 27},
    # Fisk
    "salmon": {"calories": 208, "protein": 20, "carbs": 0, "fat": 13},
    "salmon": {"calories": 208, "protein": 20, "carbs": 0, "fat": 13},
    "cod": {"calories": 82, "protein": 18, "carbs": 0, "fat": 1},
    "tuna": {"calories": 132, "protein": 28, "carbs": 0, "fat": 1},
    "shrimp": {"calories": 99, "protein": 24, "carbs": 0, "fat": 0},
    "mackerel": {"calories": 205, "protein": 19, "carbs": 0, "fat": 14},
    # Meieri & egg
    "egg": {"calories": 155, "protein": 13, "carbs": 1, "fat": 11},
    "milk": {"calories": 42, "protein": 3, "carbs": 5, "fat": 1},
    "yogurt": {"calories": 59, "protein": 10, "carbs": 4, "fat": 0},
    "greek yogurt": {"calories": 59, "protein": 10, "carbs": 3, "fat": 0},
    "skyr": {"calories": 63, "protein": 11, "carbs": 4, "fat": 0},
    "cheese": {"calories": 350, "protein": 25, "carbs": 1, "fat": 27},
    "cottage": {"calories": 98, "protein": 11, "carbs": 3, "fat": 4},
    "cottage cheese": {"calories": 98, "protein": 11, "carbs": 3, "fat": 4},
    "butter": {"calories": 717, "protein": 1, "carbs": 0, "fat": 81},
    "fløte": {"calories": 340, "protein": 2, "carbs": 3, "fat": 36},
    "cream cheese": {"calories": 342, "protein": 6, "carbs": 4, "fat": 34},
    # Korn & karbo (Oppdatert til TØRRVEKT siden kalori-algoritmen baserer seg på 50-150g porsjoner)
    "rice": {"calories": 350, "protein": 8, "carbs": 78, "fat": 1},
    "rice": {"calories": 350, "protein": 8, "carbs": 78, "fat": 1},
    "pasta": {"calories": 357, "protein": 13, "carbs": 73, "fat": 2},
    "bread": {"calories": 265, "protein": 9, "carbs": 49, "fat": 3},
    "oats": {"calories": 389, "protein": 17, "carbs": 66, "fat": 7},
    "oats": {"calories": 389, "protein": 17, "carbs": 66, "fat": 7},
    "quinoa": {"calories": 368, "protein": 14, "carbs": 64, "fat": 6},
    "tortilla": {"calories": 312, "protein": 8, "carbs": 52, "fat": 8},
    "crispbread": {"calories": 366, "protein": 11, "carbs": 66, "fat": 7},
    "potatoes": {"calories": 77, "protein": 2, "carbs": 17, "fat": 0},
    "potato": {"calories": 77, "protein": 2, "carbs": 17, "fat": 0},
    "sweet potato": {"calories": 86, "protein": 2, "carbs": 20, "fat": 0},
    "potato": {"calories": 77, "protein": 2, "carbs": 17, "fat": 0},
    # Vegetables
    "broccoli": {"calories": 34, "protein": 3, "carbs": 7, "fat": 0},
    "spinach": {"calories": 23, "protein": 3, "carbs": 4, "fat": 0},
    "tomato": {"calories": 18, "protein": 1, "carbs": 4, "fat": 0},
    "bell pepper": {"calories": 31, "protein": 1, "carbs": 6, "fat": 0},
    "carrot": {"calories": 41, "protein": 1, "carbs": 10, "fat": 0},
    "cucumber": {"calories": 15, "protein": 1, "carbs": 4, "fat": 0},
    "onion": {"calories": 40, "protein": 1, "carbs": 9, "fat": 0},
    "mushroom": {"calories": 22, "protein": 3, "carbs": 3, "fat": 0},
    "parmesan": {"calories": 431, "protein": 38, "carbs": 4, "fat": 29},
    "avokado": {"calories": 160, "protein": 2, "carbs": 9, "fat": 15},
    "corn": {"calories": 86, "protein": 3, "carbs": 19, "fat": 1},
    "peas": {"calories": 81, "protein": 5, "carbs": 14, "fat": 0},
    # Fruit
    "banana": {"calories": 89, "protein": 1, "carbs": 23, "fat": 0},
    "apple": {"calories": 52, "protein": 0, "carbs": 14, "fat": 0},
    "blueberries": {"calories": 57, "protein": 1, "carbs": 14, "fat": 0},
    "strawberries": {"calories": 32, "protein": 1, "carbs": 8, "fat": 0},
    "raspberries": {"calories": 52, "protein": 1, "carbs": 12, "fat": 0},
    "orange": {"calories": 47, "protein": 1, "carbs": 12, "fat": 0},
    "mango": {"calories": 60, "protein": 1, "carbs": 15, "fat": 0},
    # Nøtter & frø
    "mandler": {"calories": 579, "protein": 21, "carbs": 22, "fat": 50},
    "peanøttsmør": {"calories": 588, "protein": 25, "carbs": 20, "fat": 50},
    "valnøtter": {"calories": 654, "protein": 15, "carbs": 14, "fat": 65},
    "cashew": {"calories": 553, "protein": 18, "carbs": 30, "fat": 44},
    # Belgfrukter
    "linser": {"calories": 116, "protein": 9, "carbs": 20, "fat": 0},
    "beans": {"calories": 127, "protein": 9, "carbs": 21, "fat": 1},
    "chickpeas": {"calories": 164, "protein": 9, "carbs": 27, "fat": 3},
    "tofu": {"calories": 76, "protein": 8, "carbs": 2, "fat": 5},
    # Oljer & fett
    "olive oil": {"calories": 884, "protein": 0, "carbs": 0, "fat": 100},
    "avocado": {"calories": 160, "protein": 2, "carbs": 9, "fat": 15},
    "kokosolje": {"calories": 862, "protein": 0, "carbs": 0, "fat": 100},
    # Vanlige retter (estimat per porsjon / 100g)
    "pizza": {"calories": 266, "protein": 11, "carbs": 33, "fat": 10},
    "burger": {"calories": 295, "protein": 17, "carbs": 24, "fat": 14},
    "kebab": {"calories": 215, "protein": 15, "carbs": 18, "fat": 10},
    "taco": {"calories": 226, "protein": 14, "carbs": 20, "fat": 10},
    "sushi": {"calories": 143, "protein": 6, "carbs": 22, "fat": 4},
    "salad": {"calories": 65, "protein": 4, "carbs": 6, "fat": 3},
    "smoothie": {"calories": 70, "protein": 2, "carbs": 14, "fat": 1},
    "protein shake": {"calories": 120, "protein": 25, "carbs": 5, "fat": 2},
    "proteinshake": {"calories": 120, "protein": 25, "carbs": 5, "fat": 2},
    "protein powder": {"calories": 380, "protein": 80, "carbs": 5, "fat": 4},
    "proteinpulver": {"calories": 380, "protein": 80, "carbs": 5, "fat": 4},
    "whey": {"calories": 380, "protein": 80, "carbs": 5, "fat": 4},
    "granola": {"calories": 471, "protein": 10, "carbs": 64, "fat": 20},
    "müsli": {"calories": 340, "protein": 10, "carbs": 60, "fat": 7},
    "pannekake": {"calories": 227, "protein": 6, "carbs": 28, "fat": 10},
    "vaffel": {"calories": 312, "protein": 8, "carbs": 33, "fat": 17},
    "omelett": {"calories": 154, "protein": 11, "carbs": 1, "fat": 12},
    "sandwich": {"calories": 250, "protein": 12, "carbs": 30, "fat": 10},
    "wrap": {"calories": 220, "protein": 10, "carbs": 28, "fat": 8},
    "suppe": {"calories": 60, "protein": 4, "carbs": 8, "fat": 2},
    "grøt": {"calories": 71, "protein": 3, "carbs": 12, "fat": 1},
    "wok": {"calories": 120, "protein": 10, "carbs": 12, "fat": 5},
    "steak": {"calories": 271, "protein": 26, "carbs": 0, "fat": 18},
    "ribbe": {"calories": 290, "protein": 22, "carbs": 0, "fat": 22},
}

import re as _re

def estimate_macros_local(food_description: str) -> dict:
    """Estimerer makroer fra lokal database. Rask, gratis, offline!"""
    desc = food_description.lower().strip()
    
    # Prøv å finne gram-mengde i beskrivelsen (f.eks. "200g chicken breast")
    gram_match = _re.search(r'(\d+)\s*(?:g|gram)', desc)
    grams = float(gram_match.group(1)) if gram_match else 100  # Default 100g
    
    # Finn beste match i databasen
    best_match = None
    best_score = 0
    
    for food_key, macros in NUTRITION_DB.items():
        if food_key in desc:
            score = len(food_key)  # Lengre match = bedre (f.eks. "chicken breast" > "chicken")
            if score > best_score:
                best_score = score
                best_match = macros
    
    if not best_match:
        return None  # Ingen treff, bruk AI fallback
    
    # Skaler til faktisk mengde
    multiplier = grams / 100
    return {
        "calories": round(best_match["calories"] * multiplier),
        "protein": round(best_match["protein"] * multiplier),
        "carbs": round(best_match["carbs"] * multiplier),
        "fat": round(best_match["fat"] * multiplier)
    }

@app.post("/api/estimate/macros")
async def estimate_macros(request: schemas.MacroEstimateRequest, current_user: models.User = Depends(auth.get_current_user)):
    """Estimerer makroer: Lokal DB (instant) → AI fallback."""
    
    # 1. Prøv lokal næringsverdi-database (100% gratis, 0ms, offline)
    try:
        logging.info(f"🥩 Estimating macros locally: '{request.food_description[:50]}'")
        result = estimate_macros_local(request.food_description)
        if result and result["calories"] > 0:
            logging.info(f"✅ Local DB: {result}")
            return result
        else:
            logging.info("📝 Not found in local DB, using AI...")
    except Exception as e:
        logging.warning(f"⚠️ Lokal estimering failed: {str(e)[:80]}")
    
    # 2. Fallback til AI (Groq/Gemini) for ukjente matvarer
    system_prompt = """You are a precise nutrition calculator.
Estimate realistic values. Return ONLY JSON: {"calories": 500, "protein": 35, "carbs": 40, "fat": 15}"""
    user_prompt = f"Estimate macros for: {request.food_description}"

    try:
        raw = await smart_ai_call(system_prompt, user_prompt, temperature=0.1)
        return json.loads(raw)
    except Exception as e:
        logging.error(f"Macro estimate failed: {str(e)}")
        raise HTTPException(status_code=429, detail="Macro estimation unavailable.")

# ===== ØVELSESFORSLAG: WGER API (gratis, åpen kilde, ingen nøkkel!) → AI fallback =====
WGER_MUSCLE_MAP = {
    "Chest": [4],          # Pectoralis major
    "Back": [12],          # Latissimus dorsi
    "Shoulders": [2],      # Anterior deltoid
    "Biceps": [1],         # Biceps brachii
    "Triceps": [5],        # Triceps brachii
    "Legs (Quadriceps)": [10],  # Quadriceps femoris
    "Legs (Hamstrings)": [11],  # Biceps femoris
    "Glutes": [8],         # Gluteus maximus
    "Calves": [7],         # Gastrocnemius
    "Abs/Core": [6, 14],   # Rectus abdominis + Obliques
    "Push (Chest/Shoulders/Triceps)": [4, 2, 5],
    "Pull (Back/Biceps)": [12, 1],
    "Upper body": [4, 12, 2, 1, 5],
    "Lower body": [10, 11, 8, 7],
    "Full body": [4, 12, 10, 2, 6],
}

LEVEL_DEFAULTS = {
    "Beginner": {"sets": 3, "reps": "10-12"},
    "Intermediate": {"sets": 4, "reps": "8-10"},
    "Advanced": {"sets": 4, "reps": "6-8"},
}

# Cardio configuration
CARDIO_EXERCISES = {
    "Light": [
        {"name": "Brisk Walking", "icon": "🚶"},
        {"name": "Light Cycling", "icon": "🚴"},
        {"name": "Swimming (easy pace)", "icon": "🏊"},
    ],
    "Moderate": [
        {"name": "Jogging", "icon": "🏃"},
        {"name": "Rowing Machine", "icon": "🚣"},
        {"name": "Cycling", "icon": "🚴"},
        {"name": "Elliptical", "icon": "🏃"},
    ],
    "Heavy": [
        {"name": "Running", "icon": "🏃"},
        {"name": "HIIT Sprints", "icon": "⚡"},
        {"name": "Jump Rope", "icon": "🪢"},
        {"name": "Rowing Intervals", "icon": "🚣"},
        {"name": "Battle Ropes", "icon": "💪"},
    ],
}

# Smart defaults: goal → cardio level
CARDIO_DEFAULTS = {
    "Weight loss": "Light",
    "Muscle gain": "None",
    "Endurance": "Moderate",
}

# Duration in minutes: cardio_level → experience_level → minutes
CARDIO_DURATION = {
    "Light":    {"Beginner": 20, "Intermediate": 25, "Advanced": 30},
    "Moderate": {"Beginner": 25, "Intermediate": 30, "Advanced": 35},
    "Heavy":    {"Beginner": 30, "Intermediate": 35, "Advanced": 40},
}

# Sessions per week: cardio_level → number of sessions
CARDIO_SESSIONS = {
    "None": 0,
    "Light": 2,
    "Moderate": 3,
    "Heavy": 4,
}
# In-memory cache for WGER exercises: muscle_id -> [exercise_dicts]
_wger_cache = {}

def save_exercise_to_library(db, name: str, muscle_group: str, image_url=None, video_url=None, source="wger"):
    """Save exercise to local DB. Skips if already exists (dedupe by name_lower)."""
    nl = name.lower().strip()
    try:
        exists = db.query(models.ExerciseLibrary).filter_by(name_lower=nl).first()
        if not exists:
            db.add(models.ExerciseLibrary(
                name=name, name_lower=nl, muscle_group=muscle_group,
                image_url=image_url, video_url=video_url, source=source
            ))
            db.commit()
            return True
    except Exception:
        db.rollback()
    return False

def get_exercises_from_local_db(db, muscle_group: str, num: int, exclude: list = None, level: str = "Intermediate"):
    """Fetch exercises from local SQLite library. Returns formatted exercise dicts."""
    import random
    exclude = exclude or []
    exclude_lower = [e.lower() for e in exclude]
    
    # Query local DB for this muscle group
    query = db.query(models.ExerciseLibrary).filter(
        models.ExerciseLibrary.muscle_group == muscle_group,
        models.ExerciseLibrary.name_lower.notin_(exclude_lower) if exclude_lower else True
    )
    local_exercises = query.all()
    
    if not local_exercises:
        return []
    
    random.shuffle(local_exercises)
    defaults = LEVEL_DEFAULTS.get(level, LEVEL_DEFAULTS["Intermediate"])
    
    return [{
        "name": ex.name,
        "sets": defaults["sets"],
        "reps": defaults["reps"],
        "image": ex.image_url,
        "video": ex.video_url
    } for ex in local_exercises[:num]]

async def get_exercises_from_wger(muscle_group: str, num: int = 3, exclude: list = None, level: str = "Intermediate") -> list:
    """Henter øvelser fra WGER API med caching (gratis, åpen kilde, 872+ øvelser)."""
    import random
    exclude = exclude or []
    exclude_lower = [e.lower() for e in exclude]
    
    muscle_ids = WGER_MUSCLE_MAP.get(muscle_group, [4])  # Fallback til bryst
    muscle_id = random.choice(muscle_ids)
    
    # Check cache first
    if muscle_id in _wger_cache:
        cached = _wger_cache[muscle_id]
        filtered = [ex for ex in cached if ex["name"].lower() not in exclude_lower]
        random.shuffle(filtered)
        if filtered:
            defaults = LEVEL_DEFAULTS.get(level, LEVEL_DEFAULTS["Intermediate"])
            return [{"name": ex["name"], "sets": defaults["sets"], "reps": defaults["reps"], 
                      "image": ex.get("image"), "video": ex.get("video")} 
                     for ex in filtered[:num]]
    
    exercises = []
    
    async with httpx.AsyncClient(timeout=15) as http:
        # Hent øvelser for denne muskelen (språk=2 er engelsk)
        resp = await http.get(
            f"https://wger.de/api/v2/exercise/",
            params={"format": "json", "language": 2, "muscles": muscle_id, "limit": 50}
        )
        resp.raise_for_status()
        data = resp.json()
        exercise_ids = [ex["id"] for ex in data.get("results", [])]
        
        if not exercise_ids:
            raise Exception(f"No exercises found for muscle ID {muscle_id}")
        
        # Tilfeldig utvalg
        random.shuffle(exercise_ids)
        
        # Hent navn via search endpoint for hver øvelse
        all_fetched = []  # For cache: store ALL fetched exercises
        for ex_id in exercise_ids[:20]:  # Sjekk opptil 20 for å finne nok
            try:
                info_resp = await http.get(
                    f"https://wger.de/api/v2/exerciseinfo/{ex_id}/?format=json"
                )
                if info_resp.status_code != 200:
                    continue
                
                
                # exerciseinfo returnerer data med translations
                info_data = info_resp.json()
                
                # Hent engelsk navn fra translations
                ex_name = None
                for translation in info_data.get("translations", []):
                    if translation.get("language") == 2:  # Engelsk
                        ex_name = translation.get("name", "")
                        break
                
                if not ex_name:
                    # Prøv aliases eller category name
                    for translation in info_data.get("translations", []):
                        ex_name = translation.get("name", "")
                        if ex_name:
                            break
                
                if not ex_name:
                    continue
                
                # Hent bilde
                image_url = None
                if info_data.get("images"):
                    images = info_data["images"]
                    # Finn hovedbilde hvis det finnes, ellers bruk det første
                    main_image = next((img for img in images if img.get("is_main")), images[0])
                    image_url = main_image.get("image")
                
                # Hent video
                video_url = None
                if info_data.get("videos"):
                    video_url = info_data["videos"][0].get("video")
                
                all_fetched.append({"name": ex_name, "image": image_url, "video": video_url})
                
                if ex_name.lower() not in exclude_lower:
                    defaults = LEVEL_DEFAULTS.get(level, LEVEL_DEFAULTS["Intermediate"])
                    exercises.append({
                        "name": ex_name,
                        "sets": defaults["sets"],
                        "reps": defaults["reps"],
                        "image": image_url,
                        "video": video_url
                    })
            except Exception:
                continue
    
    # Cache ALL fetched exercises for this muscle_id (even excluded ones)
    if all_fetched:
        _wger_cache[muscle_id] = all_fetched
        logging.info(f"💾 Cached {len(all_fetched)} WGER exercises for muscle_id={muscle_id}")
        # Also persist to local DB for future use
        try:
            db = database.SessionLocal()
            saved_count = 0
            for ex in all_fetched:
                if save_exercise_to_library(db, ex["name"], muscle_group, ex.get("image"), ex.get("video"), "wger"):
                    saved_count += 1
            if saved_count > 0:
                logging.info(f"💾 Saved {saved_count} NEW exercises to local library for {muscle_group}")
            db.close()
        except Exception as e:
            logging.warning(f"DB save error (non-fatal): {e}")
    
    if not exercises:
        raise Exception("Could not fetch enough exercises from WGER")
    
    return exercises

@app.post("/api/generate/exercise_suggestions")
async def generate_exercise_suggestions(request: schemas.ExerciseSuggestionsRequest, current_user: models.User = Depends(auth.get_current_user)):
    """Henter øvelsessuggestions fra WGER API (gratis), med AI som fallback."""
    
    # 1. Prøv WGER API (gratis, ingen nøkkel, 872+ øvelser)
    try:
        logging.info(f"💪 Fetching exercises from WGER for '{request.muscle_group}'...")
        suggestions = await get_exercises_from_wger(
            muscle_group=request.muscle_group,
            num=request.num_suggestions or 3,
            exclude=request.existing_exercises or [],
            level=request.level or "Intermediate"
        )
        logging.info(f"✅ WGER returned {len(suggestions)} øvelser")
        return {"suggestions": suggestions}
    except Exception as e:
        logging.warning(f"⚠️ WGER failed: {str(e)[:80]}, falling back to AI")
    
    # 2. Fallback til AI (Groq/Gemini)
    system_prompt = """You are a personal trainer API.
Generate 3 DIFFERENT exercises. NEVER repeat existing exercises!
KUN JSON: {"suggestions":[{"name":"Benkpress","sets":4,"reps":"8-10"}]}"""

    import random
    variation_seed = random.randint(1000, 99999)
    styles = ["frivekter", "kabel/maskin", "kroppsvekt", "manualer", "Smith-maskin", "bands/elastikk"]
    random_style = random.choice(styles)
    
    exclude_text = ""
    if request.existing_exercises and len(request.existing_exercises) > 0:
        exclude_text = f"\nIKKE GJENTA: {', '.join(request.existing_exercises)}"
    
    user_prompt = f"3 øvelser for {request.muscle_group}. Nivå: {request.level}. Seed: {variation_seed}. Inkluder {random_style}.{exclude_text}"

    try:
        raw = await smart_ai_call(system_prompt, user_prompt, temperature=1.0)
        return json.loads(raw)
    except Exception as e:
        logging.error(f"Exercise Suggestions Error: {str(e)}")
        raise HTTPException(status_code=500, detail="Feil ved øvelsessuggestions.")


import copy

def minify_plan(plan: dict, plan_type: str) -> dict:
    if not plan:
        return plan
    minified = copy.deepcopy(plan)
    if plan_type == "diet":
        for day in minified.get("days", []):
            for meal in day.get("meals", []):
                meal.pop("ingredients", None)
                meal.pop("prep_instructions", None)
                meal.pop("image", None)
                meal.pop("video", None)
    elif plan_type == "workout":
        for day in minified.get("days", []):
            for ex in day.get("exercises", []):
                ex.pop("description", None)
                ex.pop("sets", None)
                ex.pop("reps", None)
                ex.pop("image", None)
                ex.pop("video", None)
    return minified

def _to_number(val):
    """Coerce a value like 12, '12', '12g' → 12 (0 on failure)."""
    if isinstance(val, (int, float)):
        return val
    if isinstance(val, str):
        m = re.search(r'-?\d+(?:\.\d+)?', val)
        if m:
            num = float(m.group(0))
            return int(num) if num == int(num) else num
    return 0


def _normalize_ingredient(ing):
    """Coerce any AI/template ingredient shape into the dict the UI expects:
    {name, amount, calories, protein, carbs, fat}. Handles tuples ['egg', 60],
    plain strings, and dicts that use alternate keys (weight/kcal/etc.).
    Returns None for entries without a usable name."""
    if isinstance(ing, (list, tuple)):
        name = str(ing[0]).strip() if len(ing) > 0 else ""
        grams = ing[1] if len(ing) > 1 else ""
        amount = f"{int(grams)}g" if isinstance(grams, (int, float)) else str(grams).strip()
        return {"name": name, "amount": amount, "calories": 0, "protein": 0, "carbs": 0, "fat": 0} if name else None
    if isinstance(ing, str):
        name = ing.strip()
        return {"name": name, "amount": "", "calories": 0, "protein": 0, "carbs": 0, "fat": 0} if name else None
    if isinstance(ing, dict):
        name = (ing.get("name") or ing.get("ingredient") or ing.get("item") or "").strip()
        if not name:
            return None
        amount = ing.get("amount") or ing.get("weight") or ing.get("qty") or ing.get("quantity") or ""
        return {
            "name": name,
            "amount": str(amount).strip(),
            "calories": _to_number(ing.get("calories", ing.get("kcal", ing.get("cal", 0)))),
            "protein": _to_number(ing.get("protein", ing.get("p", 0))),
            "carbs": _to_number(ing.get("carbs", ing.get("carbohydrates", ing.get("c", 0)))),
            "fat": _to_number(ing.get("fat", ing.get("f", 0))),
        }
    return None


def _normalize_ingredient_list(ings):
    """Normalize a list of ingredients, dropping ones with no usable name."""
    if not isinstance(ings, list):
        return []
    out = [_normalize_ingredient(i) for i in ings]
    return [i for i in out if i]


def merge_plan(updated: dict, original: dict, plan_type: str) -> dict:
    if not updated or not original:
        return updated or original
        
    merged = copy.deepcopy(updated)
    
    if plan_type == "diet":
        orig_meals = {}
        for d in original.get("days", []):
            for m in d.get("meals", []):
                if m.get("name"):
                    orig_meals[m["name"]] = m
                    
        for d in merged.get("days", []):
            for m in d.get("meals", []):
                name = m.get("name")
                # An unchanged meal loses its ingredients during minify, and the AI
                # sometimes returns broken/empty ones. Treat "no usable ingredients"
                # the same as missing and restore from the original by name.
                has_valid = len(_normalize_ingredient_list(m.get("ingredients"))) > 0
                if name and name in orig_meals and not has_valid:
                    orig = orig_meals[name]
                    m["ingredients"] = orig.get("ingredients", [])
                    m["prep_instructions"] = orig.get("prep_instructions", "")
                    if "macros" not in m: m["macros"] = orig.get("macros", {})
                    if "image" in orig: m["image"] = orig["image"]
                    if "video" in orig: m["video"] = orig["video"]

                # Always normalize ingredient shape (map alt keys / tuples) and drop
                # entries without a name so the UI never renders blank "()" rows.
                m["ingredients"] = _normalize_ingredient_list(m.get("ingredients"))

    elif plan_type == "workout":
        orig_exercises = {}
        for d in original.get("days", []):
            for ex in d.get("exercises", []):
                if ex.get("name"):
                    orig_exercises[ex["name"]] = ex
                    
        for d in merged.get("days", []):
            for ex in d.get("exercises", []):
                name = ex.get("name")
                if name and name in orig_exercises:
                    # Restore sets/reps if missing or empty
                    if "sets" not in ex or not ex.get("sets"):
                        orig = orig_exercises[name]
                        ex["sets"] = orig.get("sets", "3")
                        ex["reps"] = orig.get("reps", "10-12")
                        ex["description"] = orig.get("description", "")
                        if "image" in orig: ex["image"] = orig["image"]
                        if "video" in orig: ex["video"] = orig["video"]
                    
    return merged

def _parse_ai_json(raw: str):
    """Parse an AI response into a dict, tolerating markdown fences or prose
    around the JSON. Returns None if no valid JSON object can be recovered
    (e.g. the response was truncated)."""
    if not raw:
        return None
    s = raw.strip()
    # Strip ```json ... ``` / ``` ... ``` code fences
    if s.startswith("```"):
        s = re.sub(r'^```[a-zA-Z]*\s*', '', s)
        s = re.sub(r'\s*```$', '', s).strip()
    try:
        return json.loads(s)
    except json.JSONDecodeError:
        pass
    # Fall back to the outermost {...} span
    start, end = s.find('{'), s.rfind('}')
    if 0 <= start < end:
        try:
            return json.loads(s[start:end + 1])
        except json.JSONDecodeError:
            pass
    return None


@app.post("/api/chat")
async def chat_with_ai(request: schemas.ChatRequest, current_user: models.User = Depends(auth.get_current_user)):
    if request.plan_type == "workout":
        system_msg = """You are FitPal Assist.
1. Answer shortly and helpfully in English.
2. The user has sent their current workout plan in 'current_plan'.
   THIS PLAN IS MINIFIED (missing sets, reps, description) to save space.
3. Modify the WORKOUT PLAN if requested.
   - For exercises you DO NOT change, return them exactly as in the minified plan.
   - For NEW exercises you ADD, you MUST generate and include 'sets', 'reps', and 'description'.
4. Return JSON: {"role": "assistant", "content": "your text", "updated_plan": <plan or null>}"""
    else:
        system_msg = """You are FitPal Assist.
1. Answer very shortly and with emojis in English.
2. The user has sent their diet plan in 'current_plan'.
   THIS PLAN IS MINIFIED (missing ingredients, prep_instructions) to save space. Macros are still included.
3. Modify the DIET PLAN if requested.
   - For meals you DO NOT change, return them exactly as in the minified plan (without ingredients).
   - For NEW meals you ADD, you MUST generate and include 'ingredients', 'prep_instructions', and 'macros'.
4. Return JSON: {"role": "assistant", "content": "your comment", "updated_plan": <null or modified plan>}"""

    chat_history = ""
    for m in request.messages:
        chat_history += f"{m.role.upper()}: {m.content}\n"
    
    plan_context = ""
    if request.current_plan:
        minified = minify_plan(request.current_plan, request.plan_type)
        plan_context = f"\n\nCurrent plan (JSON):\n{json.dumps(minified, ensure_ascii=False)}\n"
    
    user_prompt = f"Chat History:\n{chat_history}{plan_context}\nAnswer the last question. PURE JSON."

    try:
        # Allow a large output budget — plan edits return the whole plan as JSON.
        raw = await smart_ai_call(system_msg, user_prompt, temperature=0.6, max_output_tokens=32768)
        result_json = _parse_ai_json(raw)

        # The AI response wasn't valid JSON — usually because it was too large and
        # got truncated (e.g. a big document blew past the token limit). Reply
        # gracefully and leave the plan untouched instead of returning a 500.
        if result_json is None:
            logging.warning(f"Chat: could not parse AI JSON ({len(raw or '')} chars)")
            return {
                "role": "assistant",
                "content": "⚠️ That request was too large for me to process in one go — "
                           "likely the attached document. Try asking about a smaller part, "
                           "or describe the change in a short message instead.",
                "updated_plan": None,
            }

        updated_plan = result_json.get("updated_plan")
        if updated_plan and request.current_plan:
            updated_plan = merge_plan(updated_plan, request.current_plan, request.plan_type)

        return {
            "role": "assistant",
            "content": result_json.get("content") or result_json.get("reply", "No response"),
            "updated_plan": updated_plan
        }
    except Exception as e:
        import traceback
        with open("trace.txt", "w") as f:
            traceback.print_exc(file=f)
        raise HTTPException(status_code=500, detail=str(e))

@app.post("/api/plans", response_model=schemas.SavedPlanResponse)
def save_plan(plan: schemas.SavedPlanCreate, db: Session = Depends(get_db), current_user: models.User = Depends(auth.get_current_user)):
    new_plan = models.SavedPlan(
        user_id=current_user.id,
        plan_type=plan.plan_type,
        title=plan.title,
        plan_data=json.dumps(plan.plan_data),
        week_number=plan.week_number,
        week_start_date=plan.week_start_date,
        week_end_date=plan.week_end_date
    )
    db.add(new_plan)
    db.commit()
    db.refresh(new_plan)
    return {
        "id": new_plan.id,
        "plan_type": new_plan.plan_type,
        "title": new_plan.title,
        "created_at": new_plan.created_at,
        "plan_data": json.loads(new_plan.plan_data),
        "week_number": new_plan.week_number,
        "week_start_date": new_plan.week_start_date,
        "week_end_date": new_plan.week_end_date
    }

@app.get("/api/plans", response_model=List[schemas.SavedPlanResponse])
def get_plans(db: Session = Depends(get_db), current_user: models.User = Depends(auth.get_current_user)):
    plans = db.query(models.SavedPlan).filter(models.SavedPlan.user_id == current_user.id).order_by(models.SavedPlan.created_at.desc()).all()
    result = []
    for p in plans:
        result.append({
            "id": p.id,
            "plan_type": p.plan_type,
            "title": p.title,
            "created_at": p.created_at,
            "plan_data": json.loads(p.plan_data),
            "week_number": p.week_number,
            "week_start_date": p.week_start_date,
            "week_end_date": p.week_end_date
        })
    return result

@app.delete("/api/plans/{plan_id}")
def delete_plan(plan_id: int, db: Session = Depends(get_db), current_user: models.User = Depends(auth.get_current_user)):
    plan = db.query(models.SavedPlan).filter(models.SavedPlan.id == plan_id, models.SavedPlan.user_id == current_user.id).first()
    if not plan:
        raise HTTPException(status_code=404, detail="Fant ikke planen i ditt arkiv")
    db.delete(plan)
    db.commit()
    return {"message": "Planen ble slettet fra arkivet."}

# ==========================================
# ADMIN & PIPELINE PIPES
# ==========================================
from pydantic import BaseModel
class RawRecipeInput(BaseModel):
    raw_text: str

@app.post("/api/admin/import-recipe")
def import_recipe_via_pipeline(payload: RawRecipeInput, db: Session = Depends(get_db)):
    # TODO: Legg til admin-autentisering her i produksjon
    from recipe_pipeline import clean_and_import_recipe
    result = clean_and_import_recipe(db, payload.raw_text)
    if result.get("status") == "error":
        raise HTTPException(status_code=400, detail=result.get("message"))
    return result


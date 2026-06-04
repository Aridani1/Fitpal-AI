import json
import logging
from google import genai
from google.genai import types
from sqlalchemy.orm import Session
import os
from dotenv import load_dotenv

import models
from database import engine

load_dotenv()
models.Base.metadata.create_all(bind=engine)

client = genai.Client()
logger = logging.getLogger(__name__)

PIPELINE_PROMPT = """
Du er FittPal Data Pipeline AI. Din oppgave er å ta en rå oppskrift fra en ukjent kilde (tekst, HTML, JSON) 
og skrubbe den ren, normalisere den, og formatere den slik at den passer perfekt inn i FittPal mat-databasen.

FittPal REGLER FOR OPPSKRIFTER:
1. Måltidstype (meal_type) MÅ være en av: 'Frokost', 'Lunsj', 'Middag', 'Kveldsmat', 'Snacks'
2. 'name' skal være et selgende men beskrivende navn (f.eks "Bakt Laks med Quinoa")
3. 'prep' MÅ være en kort, presis setning på maks 2-3 linjer om hvordan det tilberedes.
4. 'ingredients': En liste med ingredienser, der hvert element er en array: `["råvare", base_grams]`.
   - RÅVARENAVNET MÅ være et rent, spesifikt ord i entall (f.eks "spinat", "kyllingbryst", "potet", "eple", "havregryn"). Generiske ord eller unødvendige beskrivelser (f.eks "fersk grønn spinat", "grønnsaker", "bær") er FORBUDT.
   - base_grams ER ET HELTALL (int). Dette er "standard-mengden" man ville brukt for 1 vanlig porsjon i et normalt kosthold før algoritmen vår skalerer det. (F.eks: 150 for kylling, 80 for havregryn, 60 for spinat). IKKE bruk kopper, spiseskjeer etc.
   - IKKE ta med krydder, salt, pepper, vann, stekefett eller eddik i ingredienslisten. Systemet håndterer makroer, så vi bryr oss kun om de kalori-bærende råvarene pluss volum-grønnsaker.

Returner KUN et rent JSON-objekt i følgende nøyaktige format:
{
    "meal_type": "Middag",
    "name": "Kylling og pastasalat",
    "prep": "Bland kylling med kokt pasta, tomat, agurk og spinat.",
    "is_vegetarian": 0,
    "ingredients": [
        ["kyllingbryst", 140],
        ["pasta", 80],
        ["tomat", 80],
        ["agurk", 60],
        ["spinat", 50]
    ]
}
"""

def clean_and_import_recipe(db: Session, raw_text: str):
    """Tar inn råtekst, kaller Gemini for å rense, og lagrer i DB."""
    try:
        response = client.models.generate_content(
            model='gemini-2.5-flash',
            contents=raw_text,
            config=types.GenerateContentConfig(
                system_instruction=PIPELINE_PROMPT,
                response_mime_type="application/json",
            )
        )
        
        cleaned_data = json.loads(response.text)
        
        # Sjekk om det finnes fra før basert på navn (valgfritt)
        existing = db.query(models.MealRecipe).filter(models.MealRecipe.name == cleaned_data["name"]).first()
        if existing:
            return {"status": "error", "message": f"Oppskrift '{cleaned_data['name']}' finnes allerede."}
        
        new_meal = models.MealRecipe(
            meal_type=cleaned_data.get("meal_type", "Lunsj"),
            name=cleaned_data.get("name", "Ukjent Rett"),
            prep_instructions=cleaned_data.get("prep", ""),
            ingredients_json=json.dumps(cleaned_data.get("ingredients", [])),
            is_vegetarian=cleaned_data.get("is_vegetarian", 0)
        )
        
        db.add(new_meal)
        db.commit()
        db.refresh(new_meal)
        
        logger.info(f"Vellykket import av: {new_meal.name}")
        return {"status": "success", "recipe": cleaned_data}
        
    except Exception as e:
        logger.error(f"Feil i recipe pipeline: {str(e)}")
        return {"status": "error", "message": str(e)}


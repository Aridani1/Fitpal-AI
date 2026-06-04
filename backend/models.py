from sqlalchemy import Column, Integer, String, Float, DateTime, ForeignKey, Text
from sqlalchemy.orm import relationship
from database import Base
import datetime

class User(Base):
    __tablename__ = "users"
    id = Column(Integer, primary_key=True, index=True)
    email = Column(String, unique=True, index=True)
    name = Column(String, nullable=True)  # Brukernavn for personlig AI-hilsen
    hashed_password = Column(String)
    profile_data = Column(Text, default="{}")  # JSON-dump av profilfelter samlet av chat

    progress = relationship("TargetWeight", back_populates="user", uselist=False)
    weight_logs = relationship("WeightLog", back_populates="user")

class TargetWeight(Base):
    __tablename__ = "target_weights"
    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"))
    target_weight = Column(Float)
    start_weight = Column(Float)
    start_date = Column(DateTime, default=datetime.datetime.utcnow)

    user = relationship("User", back_populates="progress")

class WeightLog(Base):
    __tablename__ = "weight_logs"
    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"))
    weight = Column(Float)
    date = Column(DateTime, default=datetime.datetime.utcnow)

    user = relationship("User", back_populates="weight_logs")

class SavedPlan(Base):
    __tablename__ = "saved_plans"
    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"))
    plan_type = Column(String)  # f.eks 'diet' eller 'workout'
    title = Column(String)
    created_at = Column(DateTime, default=datetime.datetime.utcnow)
    plan_data = Column(String)  # JSON-dump
    week_number = Column(Integer, nullable=True)
    week_start_date = Column(String, nullable=True)  # ISO-dato f.eks '2026-04-07'
    week_end_date = Column(String, nullable=True)    # ISO-dato f.eks '2026-04-13'
    
    user = relationship("User")

class PlanCache(Base):
    __tablename__ = "plan_cache"
    id = Column(Integer, primary_key=True, index=True)
    profile_hash = Column(String, index=True)  # Hash av profildata for cache-oppslag
    plan_type = Column(String)  # 'full', 'diet', 'workout'
    plan_data = Column(Text)  # Full JSON plan
    created_at = Column(DateTime, default=datetime.datetime.utcnow)

class UserDocument(Base):
    __tablename__ = "user_documents"
    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"))
    doc_type = Column(String)  # 'lege', 'fysio', 'kostholdsveileder', 'matplan', 'treningsplan', 'vektkurve', 'annet'
    filename = Column(String)
    summary = Column(Text)  # AI-generert oppsummering
    created_at = Column(DateTime, default=datetime.datetime.utcnow)

    user = relationship("User")

class MealRecipe(Base):
    __tablename__ = "meal_recipes"
    id = Column(Integer, primary_key=True, index=True)
    meal_type = Column(String, index=True)  # Frokost, Lunsj, Middag, Kveldsmat, Snack
    name = Column(String)
    name_lower = Column(String, unique=True, index=True)  # Dedupe-nøkkel
    prep_instructions = Column(Text)
    ingredients_json = Column(Text)  # JSON-dump av base ingredients
    is_vegetarian = Column(Integer, default=0)
    image_url = Column(Text, nullable=True)
    video_url = Column(Text, nullable=True)
    created_at = Column(DateTime, default=datetime.datetime.utcnow)

class ExerciseLibrary(Base):
    __tablename__ = "exercise_library"
    id = Column(Integer, primary_key=True, index=True)
    name = Column(String, index=True)                      # "Bench Press"
    name_lower = Column(String, unique=True, index=True)   # "bench press" (dedupe-nøkkel)
    muscle_group = Column(String, index=True)               # "Chest"
    image_url = Column(Text, nullable=True)
    video_url = Column(Text, nullable=True)
    source = Column(String, default="fallback")             # "wger", "fallback", "user"
    created_at = Column(DateTime, default=datetime.datetime.utcnow)

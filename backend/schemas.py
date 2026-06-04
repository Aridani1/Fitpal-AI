from pydantic import BaseModel
from typing import Optional, List, Union
from datetime import datetime

class UserCreate(BaseModel):
    email: str
    password: str
    name: Optional[str] = None

class UserResponse(BaseModel):
    id: int
    email: Optional[str] = None
    name: Optional[str] = None

class Token(BaseModel):
    access_token: str
    token_type: str

class TokenData(BaseModel):
    email: Optional[str] = None

class UserContext(BaseModel):
    diet: str
    allergies: str
    goal: str
    days: Union[str, int, float]
    level: str
    age: Union[str, int, float]
    weight: Union[str, int, float]
    targetWeight: Union[str, int, float]
    targetWeeks: Union[str, int, float]
    height: Union[str, int, float]
    gender: str
    split: str
    activityLevel: Optional[str] = "Moderately active"
    cardio: Optional[str] = "None"
    target_day: Optional[str] = None
    blood_test_summary: Optional[str] = None

class ChatMessage(BaseModel):
    role: str
    content: str
    
class ChatRequest(BaseModel):
    messages: List[ChatMessage]
    current_plan: Optional[dict] = None
    plan_type: Optional[str] = "diet"

class CompensateRequest(BaseModel):
    current_plan: dict
    cheat_meal_description: str

class MealRequest(BaseModel):
    description: str
    meal_type: str
    daily_targets: Optional[dict] = None

class MealSuggestionsRequest(BaseModel):
    meal_type: str
    daily_targets: Optional[dict] = None

class MacroEstimateRequest(BaseModel):
    food_description: str

class DietDayRequest(BaseModel):
    context: UserContext
    day_name: str
    previously_used_ingredients: Optional[List[str]] = None
    previously_used_meals: Optional[List[str]] = None

class ExerciseSuggestionsRequest(BaseModel):
    muscle_group: str
    level: Optional[str] = "Intermediate"
    num_suggestions: Optional[int] = 3
    existing_exercises: Optional[List[str]] = []


class TargetWeightCreate(BaseModel):
    target_weight: float
    start_weight: float

class WeightLogCreate(BaseModel):
    weight: float

class WeightLogResponse(BaseModel):
    id: int
    weight: float
    date: datetime

class ProgressResponse(BaseModel):
    has_target: bool
    target_weight: Optional[float] = None
    start_weight: Optional[float] = None
    start_date: Optional[datetime] = None
    logs: List[WeightLogResponse] = []

class SavedPlanCreate(BaseModel):
    plan_type: str
    title: str
    plan_data: dict
    week_number: Optional[int] = None
    week_start_date: Optional[str] = None
    week_end_date: Optional[str] = None

class SavedPlanResponse(BaseModel):
    id: int
    plan_type: str
    title: str
    created_at: datetime
    plan_data: dict
    week_number: Optional[int] = None
    week_start_date: Optional[str] = None
    week_end_date: Optional[str] = None

class FullPlanRequest(BaseModel):
    gender: str
    age: Union[str, int, float]
    weight: Union[str, int, float]
    targetWeight: Union[str, int, float]
    targetWeeks: Union[str, int, float]
    height: Union[str, int, float]
    diet: str
    allergies: str
    goal: str
    days: Union[str, int, float]
    level: str
    split: str
    activityLevel: Optional[str] = "Moderately active"
    cardio: Optional[str] = "None"
    blood_test_summary: Optional[str] = None
    user_preferences: Optional[str] = None  # Brukerønsker fra AI-chat

class MealPlanChatRequest(BaseModel):
    messages: List[ChatMessage]  # Chat-historikk
    profile: Optional[dict] = None  # Profildata (kjønn, alder, mål etc.)
    current_week: Optional[int] = 1

class UserDocumentResponse(BaseModel):
    id: int
    doc_type: str
    filename: str
    summary: str
    created_at: datetime


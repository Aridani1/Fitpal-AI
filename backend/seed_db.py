import json
import logging
from sqlalchemy.orm import Session
from database import engine, SessionLocal
import models
from fitness_meals import FITNESS_MEALS, VEGETARIAN_MEALS

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

def seed_database():
    db = SessionLocal()
    added = 0
    skipped = 0
    
    all_local_meals = list(FITNESS_MEALS)
    for m in VEGETARIAN_MEALS:
        all_local_meals.append({**m, "is_vegetarian": True})
        
    for meal in all_local_meals:
        # Check for duplicates based on exact name or very similar
        existing = db.query(models.MealRecipe).filter(models.MealRecipe.name == meal["name"]).first()
        if not existing:
            new_meal = models.MealRecipe(
                meal_type=meal.get("type", "Lunsj"),
                name=meal.get("name"),
                prep_instructions=meal.get("prep", ""),
                ingredients_json=json.dumps(meal.get("ingredients", [])),
                is_vegetarian=1 if meal.get("is_vegetarian") else 0
            )
            db.add(new_meal)
            added += 1
            logger.info(f"Seed lagt inn: {meal['name']}")
        else:
            skipped += 1
            
    db.commit()
    db.close()
    logger.info(f"Ferdig med seed. Lagt til: {added}, Hoppet over (duplikater): {skipped}")

if __name__ == "__main__":
    seed_database()

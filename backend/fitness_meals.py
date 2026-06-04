# ===== CURATED FITNESS MEAL DATABASE =====
# Designed with a clean balance of raw materials.
# Focus on protein and volume. Nuts/fats are managed dynamically
# by AI if the user is bulking, not as default for weight loss.

MEAL_FRACTION = {"Breakfast": 0.25, "Lunch": 0.30, "Dinner": 0.30, "Late Snack": 0.15}

FITNESS_MEALS = [
    # ============ BREAKFAST ============
    {"type": "Breakfast", "name": "Classic Oatmeal with Berries",
     "prep": "Boil oats in milk. Top with banana, blueberries, and strawberries.",
     "ingredients": [("oats", 80), ("milk", 250), ("banana", 60), ("blueberries", 50), ("strawberries", 50)]},

    {"type": "Breakfast", "name": "Scrambled Eggs with Spinach and Tomato",
     "prep": "Fry eggs in a non-stick pan. Serve on whole wheat bread with plenty of spinach and tomato.",
     "ingredients": [("egg", 150), ("bread", 80), ("spinach", 60), ("tomato", 80)]},
     
    {"type": "Breakfast", "name": "Protein Pancakes with Wild Berries",
     "prep": "Blend egg, oats, cottage cheese, and protein powder. Fry as pancakes and serve with strawberries and blueberries.",
     "ingredients": [("egg", 100), ("oats", 50), ("cottage cheese", 100), ("protein powder", 30), ("blueberries", 40), ("strawberries", 40)]},

    {"type": "Breakfast", "name": "Greek Yogurt Dream",
     "prep": "Mix greek yogurt with diced apple, strawberries, and raspberries.",
     "ingredients": [("greek yogurt", 200), ("apple", 80), ("raspberries", 50), ("strawberries", 50)]},

    {"type": "Breakfast", "name": "Omelette with Ham and Greens",
     "prep": "Whisk eggs. Fry in a pan with ham, bell pepper, onion, and spinach.",
     "ingredients": [("egg", 150), ("ham", 40), ("spinach", 50), ("bell pepper", 50), ("onion", 30)]},

    {"type": "Breakfast", "name": "Whole Wheat Bread with Egg and Greens",
     "prep": "Serve fresh whole wheat bread with boiled egg, layered with spinach and cucumber.",
     "ingredients": [("bread", 80), ("egg", 100), ("spinach", 40), ("cucumber", 50)]},

    {"type": "Breakfast", "name": "Power Smoothie",
     "prep": "Blend banana, milk, oats, apple, and protein powder into a filling shake.",
     "ingredients": [("banana", 100), ("milk", 250), ("oats", 50), ("apple", 80), ("protein powder", 30)]},

    # ============ LUNCH ============
    {"type": "Lunch", "name": "Chicken with Quinoa and Colorful Vegetables",
     "prep": "Fry chicken. Mix with boiled quinoa, fresh spinach, bell pepper, and tomato.",
     "ingredients": [("chicken breast", 150), ("quinoa", 70), ("spinach", 60), ("tomato", 60), ("bell pepper", 50)]},

    {"type": "Lunch", "name": "Chicken Wrap with Crisp Salad",
     "prep": "Place chicken, cucumber, tomato, and spinach in a tortilla wrap.",
     "ingredients": [("chicken breast", 130), ("tortilla", 65), ("cucumber", 60), ("spinach", 40), ("tomato", 60)]},

    {"type": "Lunch", "name": "Tuna Salad with Egg and Greens",
     "prep": "Mix tuna, boiled egg, spinach, tomato, and plenty of cucumber.",
     "ingredients": [("tuna", 120), ("egg", 60), ("spinach", 80), ("tomato", 80), ("cucumber", 80)]},

    {"type": "Lunch", "name": "Salmon with Rice and Broccoli",
     "prep": "Fry the salmon. Serve over rice with steamed broccoli and carrot.",
     "ingredients": [("salmon", 140), ("rice", 70), ("broccoli", 80), ("carrot", 60)]},

    {"type": "Lunch", "name": "Chicken and Pasta Salad",
     "prep": "Mix chicken with boiled pasta, tomato, cucumber, and spinach.",
     "ingredients": [("chicken breast", 140), ("pasta", 80), ("tomato", 80), ("cucumber", 60), ("spinach", 50)]},

    {"type": "Lunch", "name": "Baked Sweet Potato with Protein Filling",
     "prep": "Bake sweet potato until soft. Fill with a large spoonful of cottage cheese, diced chicken, corn, and spinach.",
     "ingredients": [("sweet potato", 180), ("cottage cheese", 100), ("chicken breast", 80), ("corn", 50), ("spinach", 40)]},

    # ============ DINNER ============
    {"type": "Dinner", "name": "Chicken Wok with Fresh Colors",
     "prep": "Stir-fry chicken, broccoli, carrot, onion, and bell pepper. Serve with rice.",
     "ingredients": [("chicken breast", 160), ("rice", 80), ("broccoli", 100), ("bell pepper", 70), ("carrot", 50), ("onion", 40)]},

    {"type": "Dinner", "name": "Baked Salmon with Steamed Vegetables",
     "prep": "Bake salmon in the oven. Serve with boiled potato, steamed broccoli, onion, and carrot.",
     "ingredients": [("salmon", 160), ("potato", 200), ("broccoli", 100), ("carrot", 80), ("onion", 40)]},

    {"type": "Dinner", "name": "Creamy Pasta with Chicken and Mushroom",
     "prep": "Fry chicken and mushroom. Mix with boiled pasta and a little skyr for a protein-rich creamy sauce.",
     "ingredients": [("pasta", 90), ("chicken breast", 150), ("mushroom", 60), ("skyr", 50), ("tomato", 50)]},

    {"type": "Dinner", "name": "Beef with Oven-Baked Potatoes and Salad",
     "prep": "Fry the beef. Cut potatoes into wedges and roast them. Serve with a large tomato, cucumber, and spinach salad.",
     "ingredients": [("beef", 160), ("potato", 200), ("tomato", 80), ("spinach", 60), ("cucumber", 60)]},

    {"type": "Dinner", "name": "Luxurious Taco Bowl with Cheese",
     "prep": "Fry ground beef. Serve in a bowl with rice, corn, cheese, tomato, bell pepper, and cucumber.",
     "ingredients": [("ground beef", 150), ("rice", 80), ("corn", 50), ("cheese", 30), ("tomato", 80), ("bell pepper", 60), ("cucumber", 60)]},

    {"type": "Dinner", "name": "Cod with Root Mash and Broccoli",
     "prep": "Bake cod in the oven. Serve with boiled potatoes, a large portion of broccoli, and fresh spinach.",
     "ingredients": [("cod", 180), ("potato", 200), ("broccoli", 120), ("carrot", 80), ("spinach", 60)]},

    # ============ LATE SNACK ============
    {"type": "Late Snack", "name": "Greek Yogurt with Wild Berries",
     "prep": "Greek yogurt topped with diced apple, raspberries, and blueberries.",
     "ingredients": [("greek yogurt", 150), ("apple", 80), ("blueberries", 60), ("raspberries", 50)]},

    {"type": "Late Snack", "name": "Rich Cottage Cheese Bowl",
     "prep": "Cottage cheese topped with fresh banana slices, strawberries, blueberries, and apple.",
     "ingredients": [("cottage cheese", 150), ("banana", 60), ("blueberries", 50), ("strawberries", 40), ("apple", 60)]},

    {"type": "Late Snack", "name": "Whole Wheat Bread with Lean Cold Cuts",
     "prep": "Whole wheat bread with boiled egg, tomato, spinach, and cucumber.",
     "ingredients": [("bread", 80), ("egg", 60), ("tomato", 50), ("spinach", 30), ("cucumber", 50)]},

    {"type": "Late Snack", "name": "Protein Wrap",
     "prep": "Fry 2 eggs flat like a wrap, fill with spinach, bell pepper, and lean chicken cold cuts.",
     "ingredients": [("egg", 120), ("spinach", 50), ("bell pepper", 40), ("ham", 40)]},

    {"type": "Late Snack", "name": "Bread with Chicken and Salad",
     "prep": "Quick evening snack with bread, cucumber, and chicken cold cuts (ham).",
     "ingredients": [("bread", 80), ("ham", 50), ("cucumber", 80), ("tomato", 50)]},
         
    {"type": "Late Snack", "name": "Fresh Skyr with Fruit Pieces",
     "prep": "A container of skyr with diced apple, strawberries, and banana.",
     "ingredients": [("skyr", 150), ("apple", 100), ("strawberries", 60), ("banana", 60)]},
]

# Vegetarian replacements
VEGETARIAN_MEALS = [
    {"type": "Lunch", "name": "Quinoa Salad with Egg",
     "prep": "Mix quinoa, egg, tomato, and spinach.",
     "ingredients": [("quinoa", 80), ("egg", 100), ("tomato", 60), ("spinach", 60)]},

    {"type": "Lunch", "name": "Tofu Wok",
     "prep": "Stir-fry tofu, bell pepper, and broccoli. Serve with rice.",
     "ingredients": [("tofu", 160), ("rice", 80), ("broccoli", 100), ("bell pepper", 80)]},

    {"type": "Dinner", "name": "Vegetarian Taco Bowl",
     "prep": "Beans, rice, corn, bell pepper, and tomato in a bowl.",
     "ingredients": [("beans", 160), ("rice", 80), ("corn", 50), ("bell pepper", 60), ("tomato", 80)]},

    {"type": "Dinner", "name": "Pasta with Chickpeas",
     "prep": "Mix pasta with chickpeas, spinach, and tomato.",
     "ingredients": [("pasta", 90), ("chickpeas", 140), ("spinach", 60), ("tomato", 80)]},
]

# Mid-meal snacks (used ONLY when calorie gap is too large)
SNACK_MEALS = [
    {"type": "Snack", "name": "Protein Shake with Banana",
     "prep": "Blend milk, banana, oats, and protein powder into a quick shake.",
     "ingredients": [("milk", 250), ("banana", 100), ("oats", 40), ("protein powder", 30)]},

    {"type": "Snack", "name": "Boiled Eggs with Bread",
     "prep": "2 boiled eggs with a slice of whole wheat bread and tomato.",
     "ingredients": [("egg", 120), ("bread", 50), ("tomato", 50)]},

    {"type": "Snack", "name": "Crispbread with Cottage Cheese",
     "prep": "Spread cottage cheese on crispbread. Top with cucumber.",
     "ingredients": [("crispbread", 40), ("cottage cheese", 100), ("cucumber", 50)]},

    {"type": "Snack", "name": "Skyr Smoothie",
     "prep": "Blend skyr with strawberries and banana into a thick smoothie.",
     "ingredients": [("skyr", 150), ("strawberries", 60), ("banana", 60)]},

    {"type": "Snack", "name": "Tuna on Crispbread",
     "prep": "Place tuna on crispbread with cucumber and tomato.",
     "ingredients": [("tuna", 80), ("crispbread", 40), ("cucumber", 40), ("tomato", 40)]},

    {"type": "Snack", "name": "Apple with Cottage Cheese",
     "prep": "Cut apple into wedges and dip in cottage cheese.",
     "ingredients": [("cottage cheese", 100), ("apple", 100), ("banana", 60)]},
]

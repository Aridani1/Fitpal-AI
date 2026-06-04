import requests
def run():
    # 1. Login
    res = requests.post("http://localhost:8000/api/auth/login", data={"username": "sysam_oslo", "password": "password123"})
    if not res.ok:
        res = requests.post("http://localhost:8000/api/auth/register", json={"email": "sysam_oslo", "password": "password123", "name": "Test"})
        res = requests.post("http://localhost:8000/api/auth/login", data={"username": "sysam_oslo", "password": "password123"})
    token = res.json().get("access_token")
    print("Token ok")
    
    # 2. Generate workout
    data = {
        "gender": "Male",
        "weight": 80,
        "height": 180,
        "age": 30,
        "activity_level": "Sedentary",
        "goal": "Maintain",
        "split": "Push/Pull/Legs",
        "days": "3",
        "user_preferences": ",",
        "level": "Medium"
    }
    r2 = requests.post("http://localhost:8000/api/generate/workout_plan", json=data, headers={"Authorization": f"Bearer {token}"})
    print(r2.status_code)
    print(r2.text)

if __name__ == "__main__":
    run()

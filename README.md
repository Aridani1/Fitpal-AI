# FitPal

FitPal is an AI-driven web application designed for personal training and diet planning. By leveraging advanced artificial intelligence (OpenAI and Google GenAI), FitPal provides you with tailored weekly workout and diet plans, interactive follow-up through a chatbot, and dynamic progress tracking.

## Features

- **AI-generated Plans**: Get automatically generated weekly workout and diet plans tailored to your goals.
- **Interactive Chatbot**: Discuss your progress, ask for adjustments to your plan, or get tips and advice directly from FitPal's AI assistant.
- **Progress Tracking (Progress Dashboard)**: Monitor your workouts with visual graphs and statistics.
- **Shopping List Generator**: Have a shopping list automatically created based on your weekly diet plan.
- **Robust AI Fallback**: The system uses a multi-key/multi-model fallback strategy to ensure AI services are always available and stable.

## Tech Stack

**Frontend:**
- [React](https://reactjs.org/)
- [Vite](https://vitejs.dev/)
- React Router DOM
- Recharts (for data visualization)

**Backend:**
- [FastAPI](https://fastapi.tiangolo.com/) (Python)
- SQLite (for local data storage)
- Integration with OpenAI and Google GenAI APIs

## Getting Started

### Prerequisites
- [Node.js](https://nodejs.org/) (recommended: v18+)
- [Python 3.10+](https://www.python.org/)

### Installation

1. **Clone the repository (or download the files):**
   ```bash
   git clone <your-repo-url>
   cd FitPal
   ```

2. **Set up the frontend:**
   ```bash
   npm install
   ```

3. **Set up the backend:**
   Go to the `backend` folder and create a virtual environment (recommended).
   Make sure to copy `.env.example` to `.env` inside `backend/` and enter the necessary API keys (for OpenAI and Google GenAI).
   ```bash
   cd backend
   python -m venv venv
   # Activate the environment (Windows)
   .\venv\Scripts\activate
   # Activate the environment (Mac/Linux)
   # source venv/bin/activate
   pip install -r requirements.txt
   ```

### Running the application

The easiest way to start the application on Windows is by running `start.bat`.
This will automatically launch both the React frontend and the FastAPI backend in separate command windows.

**Manual startup:**
- **Frontend**: Run `npm run dev` in the project's root folder. Available at `http://localhost:5173`.
- **Backend**: Go to the `backend` folder, activate the virtual environment, and run `uvicorn main:app --reload`. The API is available at `http://localhost:8000`.

## Project Structure

- `/src`: Contains the React source code, components (e.g., `ProgressDashboard.jsx`, `ProfileChat.jsx`), pages, and routing.
- `/backend`: Contains the FastAPI application (`main.py`, `models.py`, `schemas.py`, etc.), the database connection, and the AI logic (pipeline and fallback).

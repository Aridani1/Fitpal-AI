import { useState, useEffect, useRef } from 'react';
import Chatbot from '../components/Chatbot';
import ProfileChat from '../components/ProfileChat';
import ProgressDashboard from '../components/ProgressDashboard';
import { jsonrepair } from 'jsonrepair';
import { useReactToPrint } from 'react-to-print';
const parsePartialJSON = (jsonString) => {
  try { return JSON.parse(jsonString); } catch(e) {}
  try { return JSON.parse(jsonrepair(jsonString)); } catch(e) {}
  return null;
};

export default function Planner({ setIsAuthenticated }) {
  const printRef = useRef(null);
  const [activeTab, setActiveTab] = useState('profile');
  const [chatSessionId, setChatSessionId] = useState(0);
  const [pendingNextWeek, setPendingNextWeek] = useState(false); // Venter på vektlogging før ny uke
  const [pendingWorkoutGeneration, setPendingWorkoutGeneration] = useState(false);
  const [loadingDayIdx, setLoadingDayIdx] = useState(null);
  const [expandedSections, setExpandedSections] = useState({
    vital: true,
    diet: false,
    workout: false,
    method: false
  });
  const [entryMethod, setEntryMethod] = useState('ai');
  const [planMethod, setPlanMethod] = useState('ai');

  // Plan-tidslinje: Lagre startdato i localStorage for persistens
  const [planStartDate, setPlanStartDate] = useState(() => {
    const saved = localStorage.getItem('fitpal_plan_start');
    return saved ? new Date(saved) : null;
  });

  // Eksplisitt uke-teller som inkrementeres ved generering av ny ukeplan
  const [generatedWeek, setGeneratedWeek] = useState(() => {
    return parseInt(localStorage.getItem('fitpal_generated_week') || '0');
  });

  // Beregn nåværende uke: MAX av tid-basert og eksplisitt teller
  const now = new Date();
  const totalWeeks = parseInt(planStartDate ? (localStorage.getItem('fitpal_plan_weeks') || '12') : '12');
  const timeBasedWeek = planStartDate ? Math.max(1, Math.ceil((now - new Date(planStartDate)) / (7 * 24 * 60 * 60 * 1000))) : 0;
  const currentWeek = Math.max(timeBasedWeek, generatedWeek);
  const planActive = planStartDate && currentWeek >= 1 && currentWeek <= totalWeeks;
  const planExpired = planStartDate && currentWeek > totalWeeks;

  const startPlan = () => {
    const startDate = new Date();
    // Use AI-provided targetWeeks, or compute from weight goal
    let weeks = formData.targetWeeks;
    if (!weeks || weeks === '0') {
      const w = parseFloat(formData.weight);
      const tw = parseFloat(formData.targetWeight);
      if (w && tw && w !== tw) {
        const diff = Math.abs(w - tw);
        weeks = w > tw 
          ? String(Math.max(Math.round(diff / 0.75), 4))   // loss: ~0.75 kg/week
          : String(Math.max(Math.round(diff / 0.35), 4));  // gain: ~0.35 kg/week
      } else {
        weeks = '12';
      }
    }
    localStorage.setItem('fitpal_plan_start', startDate.toISOString());
    localStorage.setItem('fitpal_plan_weeks', weeks);
    localStorage.setItem('fitpal_generated_week', '1');
    setPlanStartDate(startDate);
    setGeneratedWeek(1);
  };

  const resetPlan = async () => {
    if (!window.confirm('⚠️ Are you sure? This will delete all plan data and let you start fresh with new goals.\n\nYour basic info (gender, age, height) will be kept.')) return;
    
    // 1. Call backend to clear progress + dynamic profile fields
    try {
      const token = localStorage.getItem('token');
      await fetch('http://localhost:8000/api/progress/reset', {
        method: 'DELETE',
        headers: { 'Authorization': `Bearer ${token}` }
      });
    } catch (e) { console.error('Backend reset failed:', e); }

    // 2. Clear localStorage caches
    localStorage.removeItem('fitpal_plan_start');
    localStorage.removeItem('fitpal_plan_weeks');
    localStorage.removeItem('fitpal_diet_plan');
    localStorage.removeItem('fitpal_workout_plan');
    localStorage.removeItem('fitpal_generated_week');
    localStorage.removeItem('fitpal_shopping_list');
    localStorage.removeItem('fitpal_checked_meals');
    localStorage.removeItem('fitpal_checked_shopping');

    // 3. Clear frontend plan state
    setPlanStartDate(null);
    setGeneratedWeek(0);
    setDietPlan(null);
    setWorkoutPlan(null);
    setShoppingList(null);
    setCheckedMeals({});
    setCheckedShoppingItems({});

    // 4. Clear dynamic profile fields, keep static ones
    setFormData(prev => ({
      gender: prev.gender || '',
      age: prev.age || '',
      height: prev.height || '',
      activityLevel: prev.activityLevel || '',
      weight: '',
      targetWeight: '',
      targetWeeks: '',
      diet: '',
      allergies: '',
      goal: '',
      days: '',
      level: '',
      split: ''
    }));
    setProfileComplete(false);
    setProfilePreferences('');
    setIsReturningUser(false);
    setUserPreferences('');
    setPendingNextWeek(false);

    // 5. Force ProfileChat to remount fresh
    setChatSessionId(prev => prev + 1);
    setActiveTab('profile');
  };
  const [customMeal, setCustomMeal] = useState({ type: 'Breakfast', name: '', calories: '', protein: '', carbs: '', fat: '' });
  const [editingMeal, setEditingMeal] = useState(null); // { dayIdx, mealIdx }
  const [draggedMeal, setDraggedMeal] = useState(null); // { dayIdx, mealIdx } for drag & drop
  const [isEstimating, setIsEstimating] = useState(false);
  const [aiMealSuggestions, setAiMealSuggestions] = useState(null);
  
  // Health/Blood Test State
  const [bloodTestFile, setBloodTestFile] = useState(null);
  const [isAnalyzingBloodTest, setIsAnalyzingBloodTest] = useState(false);

  // Document Upload State
  const [userDocuments, setUserDocuments] = useState([]);
  const [isUploadingDoc, setIsUploadingDoc] = useState(false);
  const [selectedDocType, setSelectedDocType] = useState('annet');

  // Profile-specific Blood Test Toggle
  const [useBloodTest, setUseBloodTest] = useState(false);
  const [profileBloodTestFile, setProfileBloodTestFile] = useState(null);

  // Workout editing state
  const [customExercise, setCustomExercise] = useState({ name: '', sets: '', reps: '' });
  const [editingExercise, setEditingExercise] = useState(null); // { dayIdx, exIdx }
  const [draggedExercise, setDraggedExercise] = useState(null);
  const [exerciseEntryMethod, setExerciseEntryMethod] = useState('manual');
  const [selectedMuscleGroup, setSelectedMuscleGroup] = useState('Chest');
  const [isExerciseLoading, setIsExerciseLoading] = useState(false);
  const [aiExerciseSuggestions, setAiExerciseSuggestions] = useState(null);

  const MUSCLE_GROUPS = [
    'Chest', 'Back', 'Shoulders', 'Biceps', 'Triceps', 'Legs (Quadriceps)',
    'Legs (Hamstrings)', 'Glutes', 'Calves', 'Abs/Core',
    'Push (Chest/Shoulders/Triceps)', 'Pull (Back/Biceps)',
    'Upper body', 'Lower body', 'Full body'
  ];

  const [formData, setFormData] = useState({
    gender: '',
    age: '',
    weight: '',
    targetWeight: '',
    targetWeeks: '',
    height: '',
    diet: '',
    allergies: '',
    goal: '',
    days: '',
    level: '',
    split: '',
    activityLevel: '',
    cardio: ''
  });

  const [activeDayIdx, setActiveDayIdx] = useState(0);

  const [isDietLoading, setIsDietLoading] = useState(false);
  const [isWorkoutLoading, setIsWorkoutLoading] = useState(false);
  const [isShoppingLoading, setIsShoppingLoading] = useState(false);
  const [isMealLoading, setIsMealLoading] = useState(false);

  // AI-Assistent Chat State
  const [generationMode, setGenerationMode] = useState('none');
  const [userPreferences, setUserPreferences] = useState('');
  const [userName, setUserName] = useState('');
  const [isCompensating, setIsCompensating] = useState(false);

  // Profile Chat State
  const [profileComplete, setProfileComplete] = useState(false);
  const [profilePreferences, setProfilePreferences] = useState('');
  const [profileHydrated, setProfileHydrated] = useState(false);
  const [isReturningUser, setIsReturningUser] = useState(false);

  const handleFieldsExtracted = (fields) => {
    const stringified = Object.fromEntries(
      Object.entries(fields || {}).map(([k, v]) => [k, v == null ? '' : String(v)])
    );
    setFormData(prev => ({ ...prev, ...stringified }));
  };

  const handleProfileComplete = (prefs) => {
    setProfileComplete(true);
    setProfilePreferences(prefs || '');
  };
  
  const getInitialDietPlan = () => {
    try {
      const saved = localStorage.getItem('fitpal_diet_plan');
      if (saved) {
          const parsed = JSON.parse(saved);
          if (parsed && parsed.days) {
              const ALL = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"];
              while(parsed.days.length < 7) {
                  const existingNames = parsed.days.map(d => d.name);
                  const missing = ALL.find(n => !existingNames.includes(n));
                  if(missing) parsed.days.push({name: missing, meals: []});
                  else break;
              }
          }
          return parsed;
      }
      return null;
    } catch { return null; }
  };

  const [dietPlan, setDietPlan] = useState(getInitialDietPlan);

  const [workoutPlan, setWorkoutPlan] = useState(() => {
    try {
      const saved = localStorage.getItem('fitpal_workout_plan');
      return saved ? JSON.parse(saved) : null;
    } catch { return null; }
  });

  const [shoppingList, setShoppingList] = useState(() => {
    try {
      const saved = localStorage.getItem('fitpal_shopping_list');
      return saved ? JSON.parse(saved) : null;
    } catch { return null; }
  });

  const [checkedMeals, setCheckedMeals] = useState(() => {
    try {
      const saved = localStorage.getItem('fitpal_checked_meals');
      return saved ? JSON.parse(saved) : {};
    } catch { return {}; }
  });

  const [checkedShoppingItems, setCheckedShoppingItems] = useState(() => {
    try {
      const saved = localStorage.getItem('fitpal_checked_shopping');
      return saved ? JSON.parse(saved) : {};
    } catch { return {}; }
  });
  const [showOwnedItems, setShowOwnedItems] = useState(false);
  const [checkedWorkouts, setCheckedWorkouts] = useState(() => {
    try {
      const saved = localStorage.getItem('fitpal_checked_workouts');
      return saved ? JSON.parse(saved) : {};
    } catch { return {}; }
  });
  const [refreshProgress, setRefreshProgress] = useState(0);

  // Sync to localStorage when they change
  useEffect(() => {
    if (activeTab === 'workout' && localStorage.getItem('pendingWorkoutChat') === 'true') {
      localStorage.removeItem('pendingWorkoutChat');
      openWorkoutChat();
    }
  }, [activeTab]);

  useEffect(() => {
    if (dietPlan) localStorage.setItem('fitpal_diet_plan', JSON.stringify(dietPlan));
    else localStorage.removeItem('fitpal_diet_plan');
  }, [dietPlan]);

  useEffect(() => {
    if (workoutPlan) localStorage.setItem('fitpal_workout_plan', JSON.stringify(workoutPlan));
    else localStorage.removeItem('fitpal_workout_plan');
  }, [workoutPlan]);

  useEffect(() => {
    if (shoppingList) localStorage.setItem('fitpal_shopping_list', JSON.stringify(shoppingList));
    else localStorage.removeItem('fitpal_shopping_list');
  }, [shoppingList]);

  useEffect(() => {
    localStorage.setItem('fitpal_checked_meals', JSON.stringify(checkedMeals));
  }, [checkedMeals]);

  useEffect(() => {
    localStorage.setItem('fitpal_checked_shopping', JSON.stringify(checkedShoppingItems));
  }, [checkedShoppingItems]);

  useEffect(() => {
    localStorage.setItem('fitpal_checked_workouts', JSON.stringify(checkedWorkouts));
  }, [checkedWorkouts]);

  // Arkiv State
  const [savedPlans, setSavedPlans] = useState([]);
  const [previewPlan, setPreviewPlan] = useState(null); // Når noen trykker på en plan i arkivet
  const [archiveOpen, setArchiveOpen] = useState({ diet: true, workout: true });

  const toggleSection = (section) => {
    setExpandedSections(prev => ({...prev, [section]: !prev[section]}));
  };

  const handleChange = (e) => {
    setFormData({...formData, [e.target.name]: e.target.value});
  };

  // Hent brukernavn ved innlogging
  useEffect(() => {
    const fetchUserName = async () => {
      try {
        const token = localStorage.getItem('token');
        if (!token) return;
        const res = await fetch('http://localhost:8000/api/me', {
          headers: { 'Authorization': `Bearer ${token}` }
        });
        if (res.ok) {
          const data = await res.json();
          setUserName(data.name || data.email?.split('@')[0] || '');
        }
      } catch (e) { console.log('Could not fetch user info'); }
    };
    fetchUserName();
  }, []);

  // Hydrate persisted chat-collected profile so returning users skip re-onboarding.
  useEffect(() => {
    const hydrateProfile = async () => {
      try {
        const token = localStorage.getItem('token');
        if (!token) { setProfileHydrated(true); return; }
        const res = await fetch('http://localhost:8000/api/profile', {
          headers: { 'Authorization': `Bearer ${token}` }
        });
        if (res.ok) {
          const data = await res.json();
          const stored = data.profile || {};
          if (Object.keys(stored).length > 0) {
            setFormData(prev => ({ ...prev, ...stored }));
            // Returning user heuristic: weight + targetWeight already known.
            if (stored.weight && stored.targetWeight) setIsReturningUser(true);
            if (stored.user_preferences) setProfilePreferences(stored.user_preferences);
          }
        }
      } catch (e) { console.log('Could not hydrate profile'); }
      finally { setProfileHydrated(true); }
    };
    hydrateProfile();
  }, []);

  // AI Matplan Chat - trigger chatbot-modus
  const openMealChat = (nextWeek = false) => {
    if (nextWeek) {
      const newWeek = currentWeek + 1;
      setGeneratedWeek(newWeek);
      localStorage.setItem('fitpal_generated_week', String(newWeek));
    }
    setActiveTab('diet');
    setGenerationMode('none'); // reset first
    setTimeout(() => setGenerationMode('diet'), 50); // trigger effect in Chatbot
    localStorage.setItem('pendingWorkoutChat', 'true');
  };

  const openWorkoutChat = () => {
    setGenerationMode('none'); 
    setTimeout(() => setGenerationMode('workout'), 50);
  };

  // Chatbot callback
  const onPrefsReady = (prefs, mode) => {
    setGenerationMode('none');
    if (prefs === null) return; // cancelled
    
    if (mode === 'diet') {
      setUserPreferences(prefs || '');
      handleGenerateDiet(null, false, prefs || '');
    } else if (mode === 'workout') {
      // Lagre workout prefs midlertidig og fetch!
      fetchWorkoutPlan(prefs || '');
    }
  };

  const handleLogout = () => {
    // Clear ALL user-specific localStorage data to prevent plan leakage between users
    localStorage.removeItem('token');
    localStorage.removeItem('fitpal_plan_start');
    localStorage.removeItem('fitpal_plan_weeks');
    localStorage.removeItem('fitpal_diet_plan');
    localStorage.removeItem('fitpal_workout_plan');
    localStorage.removeItem('fitpal_generated_week');
    localStorage.removeItem('fitpal_shopping_list');
    localStorage.removeItem('fitpal_checked_meals');
    localStorage.removeItem('fitpal_checked_shopping');
    localStorage.removeItem('fitpal_checked_workouts');
    localStorage.removeItem('pendingWorkoutChat');
    setIsAuthenticated(false);
  };

  const toggleMeal = (dayIdx, mealIdx) => {
    const key = `${dayIdx}-${mealIdx}`;
    setCheckedMeals(prev => ({
      ...prev,
      [key]: !prev[key]
    }));
  };

  const toggleShoppingItem = (item) => {
    setCheckedShoppingItems(prev => ({
      ...prev,
      [item]: !prev[item]
    }));
  };

  const handlePlanUpdate = (newPlan) => {
      setDietPlan(newPlan);
      // Nullstill handleliste slik at den må fetches på nytt med nye ingredienser!
      setShoppingList(null); 
  };

  const restoreFromArchive = (plan) => {
    if (plan.plan_type === 'diet') {
      const pd = plan.plan_data;
      if (pd && pd.days) {
          const ALL = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"];
          while(pd.days.length < 7) {
              const existingNames = pd.days.map(d => d.name);
              const missing = ALL.find(n => !existingNames.includes(n));
              if(missing) pd.days.push({name: missing, meals: []});
              else break;
          }
      }
      setDietPlan(pd);
      // Nullstill handleliste slik at den må fetches på nytt med nye ingredienser!
      setShoppingList(null); 
    } else if (plan.plan_type === 'workout') {
      const pd = plan.plan_data;
      if (pd && pd.days) {
          const ALL = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"];
          while(pd.days.length < 7) {
              const existingNames = pd.days.map(d => d.name);
              const missing = ALL.find(n => !existingNames.includes(n));
              if(missing) pd.days.push({name: missing, workout: "Rest day", exercises: []});
              else break;
          }
      }
      setWorkoutPlan(pd);
    }
  };

  const savePlanToArchive = async (planData, typeStr) => {
      if (!planData) return;

      // Beregn ukeinfo: mandag-fredag for gjeldende uke
      const now = new Date();
      const dayOfWeek = now.getDay(); // 0=søndag, 1=mandag, ...
      const mondayOffset = dayOfWeek === 0 ? -6 : 1 - dayOfWeek;
      const monday = new Date(now);
      monday.setDate(now.getDate() + mondayOffset);
      const friday = new Date(monday);
      friday.setDate(monday.getDate() + 4);

      // Hent eksisterende planer for å finne neste uke-nummer (Uke 1, 2, 3...)
      let nextWeekNum = 1;
      try {
        const token = localStorage.getItem('token');
        const existingRes = await fetch('http://localhost:8000/api/plans', {
          headers: {'Authorization': `Bearer ${token}`}
        });
        if (existingRes.ok) {
          const existing = await existingRes.json();
          const maxWeek = existing.reduce((max, p) => Math.max(max, p.week_number || 0), 0);
          nextWeekNum = maxWeek + 1;
        }
      } catch(e) { /* ignorer, bruk 1 */ }

      const formatDate = (d) => d.toLocaleDateString('en-US', { day: 'numeric', month: 'short' });
      const weekLabel = `Week ${nextWeekNum} (${formatDate(monday)} - ${formatDate(friday)})`;

      const title = prompt(`Give the plan a name for the archive:`, `${typeStr === 'diet' ? 'Diet Plan' : 'Workout Program'} - ${weekLabel}`);
      if (!title) return;

      try {
        const token = localStorage.getItem('token');
        const isoStart = monday.toISOString().split('T')[0];
        const isoEnd = friday.toISOString().split('T')[0];
        const res = await fetch('http://localhost:8000/api/plans', {
          method: 'POST',
          headers: {'Content-Type': 'application/json', 'Authorization': `Bearer ${token}`},
          body: JSON.stringify({ 
            plan_type: typeStr, 
            title: title, 
            plan_data: planData,
            week_number: nextWeekNum,
            week_start_date: isoStart,
            week_end_date: isoEnd
          })
        });
        if (res.ok) {
           alert(`✅ "${title}" is now saved to the archive!`);
        } else {
           alert("Error saving to archive.");
        }
      } catch (e) {
        console.error(e);
      }
  };

  const deleteFromArchive = async (id, e) => {
      e.stopPropagation();
      const token = localStorage.getItem('token');
      try {
        const res = await fetch(`http://localhost:8000/api/plans/${id}`, {
          method: 'DELETE',
          headers: {'Authorization': `Bearer ${token}`}
        });
        if (res.ok) {
           setSavedPlans(prev => prev.filter(p => p.id !== id));
        }
      } catch (e) {
        console.error(e);
      }
  };

  const handleExportPDF = useReactToPrint({
    contentRef: printRef,
    documentTitle: previewPlan?.title || 'FitPal-Plan',
  });

  const handleCompensate = async (cheatText) => {
    if (!cheatText || !dietPlan) return;
    setIsCompensating(true);
    try {
      const token = localStorage.getItem('token');
      const response = await fetch('http://localhost:8000/api/compensate', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', 'Authorization': `Bearer ${token}` },
        body: JSON.stringify({ current_plan: dietPlan, cheat_meal_description: cheatText })
      });
      if (response.ok) {
        const newDietPlan = await response.json();
        handlePlanUpdate(newDietPlan);
        alert("✅ AI has now recalibrated your diet path! Calories for the rest of the week are cut/adjusted to compensate.");
      } else {
        const err = await response.json();
        alert("Error during compensation: " + err.detail);
      }
    } catch (e) {
      console.error(e);
      alert("Network error finding server.");
    } finally {
      setIsCompensating(false);
    }
  };

  const handleGenerateDiet = async (customSummary = null, dietOnly = false, chatPreferences = null, overrideFormData = null) => {
    const dataToUse = overrideFormData || formData;
    const wDiff = parseFloat(dataToUse.weight) - parseFloat(dataToUse.targetWeight);
    const uker = parseFloat(dataToUse.targetWeeks);
    
    const goalLower = (dataToUse.goal || '').toLowerCase();
    if (wDiff > 0 && goalLower.includes('loss')) {
      const kgPerWeek = wDiff / uker;
      if (kgPerWeek > 1.2) {
        alert(`❌ SCIENTIFIC WARNING:\nYou are trying to lose ${kgPerWeek.toFixed(1)} kg per week. The absolute maximum for safe and sustainable weight loss is approx 1.0 kg per week.\n\nPlease increase your timeframe to build a health-promoting routine.`);
        return;
      }
    } else if (wDiff < 0 && (goalLower.includes('muscle') || goalLower.includes('gain'))) {
      const kgPerWeek = Math.abs(wDiff) / uker;
      if (kgPerWeek > 0.8) {
        alert(`❌ WARNING:\nGaining ${kgPerWeek.toFixed(1)} kg of pure muscle per week is clinically impossible.\n\nPlease extend your plan over more weeks for an optimal ("lean") gain.`);
        return;
      }
    }

    setIsDietLoading(true);
    setCheckedMeals({});
    setActiveDayIdx(0);
    setDietPlan(null);
    if (!dietOnly) setWorkoutPlan(null);
    setShoppingList(null); 
    if (!planStartDate) startPlan();
    setActiveTab('diet');

    try {
      const token = localStorage.getItem('token');
      
      const targetRes = await fetch('http://localhost:8000/api/progress/target', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', 'Authorization': `Bearer ${token}` },
        body: JSON.stringify({ 
           start_weight: parseFloat(dataToUse.weight) || 0,
           target_weight: parseFloat(dataToUse.targetWeight) || 0,
           target_weeks: parseFloat(dataToUse.targetWeeks) || 12
        })
      });
      if (targetRes.ok) setRefreshProgress(r => r + 1); 

      const summaryToUse = customSummary || dataToUse.blood_test_summary;
      const basePayload = { ...dataToUse, blood_test_summary: summaryToUse, user_preferences: chatPreferences || userPreferences || null };
      
      // Force all fields to string to satisfy Pydantic StrictStr requirements,
      // as localStorage might contain numeric values
      const payload = Object.fromEntries(
        Object.entries(basePayload).map(([k, v]) => [k, v === null || v === undefined ? '' : String(v)])
      );

      if (dietOnly) {
        // Diet-only: bruker /api/generate/diet (Gemini, kun matplan = mer plass til 7 dager)
        const response = await fetch('http://localhost:8000/api/generate/diet', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json', 'Authorization': `Bearer ${token}` },
          body: JSON.stringify(payload),
        });
        if (!response.ok) {
          if (response.status === 401) { alert("🔒 Your login has expired."); handleLogout(); return; }
          alert("Error during generation. Please try again.");
          setIsDietLoading(false);
          return;
        }
        const reader = response.body.getReader();
        const decoder = new TextDecoder("utf-8");
        let fullText = "";
        while (true) {
          const { done, value } = await reader.read();
          if (done) break;
          fullText += decoder.decode(value, {stream: true});
        }
        const dietData = JSON.parse(fullText);
        if (dietData && !dietData.error) {
          setDietPlan(dietData);
        } else {
          alert("AI generation failed: " + (dietData?.error || "Unknown error"));
        }
      } else {
        // Diet plan from local DB
        const response = await fetch('http://localhost:8000/api/generate/diet_plan', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json', 'Authorization': `Bearer ${token}` },
          body: JSON.stringify(payload),
        });
        if (!response.ok) {
          if (response.status === 401) { alert("🔒 Your login has expired."); handleLogout(); return; }
          alert("Error during generation. Please try again.");
          setIsDietLoading(false);
          return;
        }
        const data = await response.json();
        if (data.diet) {
          const ALL = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"];
          while(data.diet.days && data.diet.days.length < 7) {
              const existingNames = data.diet.days.map(d => d.name);
              const missing = ALL.find(n => !existingNames.includes(n));
              if(missing) data.diet.days.push({name: missing, meals: []});
              else break;
          }
          setDietPlan(data.diet);
        }
      }

    } catch (error) {
      console.error(error);
      alert("Network error (Details: " + error.message + "). Check if Node/Python backend is running.");
    } finally {
      setIsDietLoading(false);
    }
  };



  const fetchWorkoutPlan = async (workoutPrefs = '') => {
    setIsWorkoutLoading(true);
    setActiveDayIdx(0);
    setWorkoutPlan(null);
    if (!planStartDate) startPlan();
    setActiveTab('workout');
    try {
      const token = localStorage.getItem('token');
      const basePayload = { ...formData, user_preferences: workoutPrefs || null };
      const payload = Object.fromEntries(
        Object.entries(basePayload).map(([k, v]) => [k, v === null || v === undefined ? '' : String(v)])
      );
      const response = await fetch('http://localhost:8000/api/generate/workout_plan', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', 'Authorization': `Bearer ${token}` },
        body: JSON.stringify(payload),
      });

      if (!response.ok) {
         alert("Could not generate workout plan.");
         return;
      }
      
      const data = await response.json();
      if (data.workout) {
        setWorkoutPlan(data.workout);
      }
    } catch (e) {
      console.error(e);
      alert("Network error during workout plan generation.");
    } finally {
      setIsWorkoutLoading(false);
    }
  };

  const fetchShoppingList = async () => {
    setIsShoppingLoading(true);
    try {
      const token = localStorage.getItem('token');
      console.log('[Shopping] Sending dietPlan to backend:', dietPlan ? `${dietPlan.days?.length || 0} days` : 'null');
      const response = await fetch('http://localhost:8000/api/generate/shopping', {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          'Authorization': `Bearer ${token}` 
        },
        body: JSON.stringify({ current_plan: dietPlan, messages: [] }),
      });

      if (response.ok) {
        const data = await response.json();
        const categories = data.categories || [];
        console.log('[Shopping] Got categories:', categories.length);
        setShoppingList(categories);
        // Auto-check pantry items (fresh=false) on first load
        const savedChecks = localStorage.getItem('fitpal_checked_shopping');
        if (!savedChecks || savedChecks === '{}') {
          const pantryChecks = {};
          categories.forEach(cat => {
            if (!cat.fresh) cat.items.forEach(item => { pantryChecks[item] = true; });
          });
          setCheckedShoppingItems(pantryChecks);
        }
      } else {
        const errText = await response.text();
        console.error('[Shopping] Backend error:', response.status, errText);
        alert(`Could not generate shopping list (${response.status}). Check if your diet plan has ingredients.`);
      }
    } catch (e) {
      console.error('[Shopping] Network error:', e);
      alert("Network error generating shopping list. Is the backend running?");
    } finally {
      setIsShoppingLoading(false);
    }
  };

  const fetchArchive = async () => {
    try {
      const token = localStorage.getItem('token');
      const res = await fetch('http://localhost:8000/api/plans', {
        headers: {'Authorization': `Bearer ${token}`}
      });
      if (res.ok) {
        const data = await res.json();
        setSavedPlans(data);
      }
    } catch(e) { console.error(e); }
  }

  const handleGenerateCustomDiet = () => {
    let bmr = 0;
    const w = parseFloat(formData.weight) || 80;
    const h = parseFloat(formData.height) || 180;
    const a = parseFloat(formData.age) || 25;
    if (formData.gender === 'Mann') {
      bmr = 10 * w + 6.25 * h - 5 * a + 5;
    } else {
      bmr = 10 * w + 6.25 * h - 5 * a - 161;
    }
    const tdee = bmr * 1.55; 
    let targetKcal = tdee;
    const gLower = (formData.goal || '').toLowerCase();
    if (gLower.includes('loss')) targetKcal -= 500;
    if (gLower.includes('muscle') || gLower.includes('gain')) targetKcal += 300;
    
    targetKcal = Math.round(targetKcal);
    const targetPro = Math.round(w * 2);
    const targetFat = Math.round(w * 0.8);
    const targetCarb = Math.round((targetKcal - (targetPro * 4 + targetFat * 9)) / 4);

    const newDietPlan = {
      explanation: "This is your custom, self-made diet plan.",
      time_estimate: `${formData.targetWeeks} weeks (Manual estimate)`,
      daily_targets: { calories: targetKcal, protein: targetPro, carbs: targetCarb, fat: targetFat },
      isCustom: true,
      days: [
        { name: "Monday", meals: [] }, { name: "Tuesday", meals: [] }, { name: "Wednesday", meals: [] },
        { name: "Thursday", meals: [] }, { name: "Friday", meals: [] }, { name: "Saturday", meals: [] }, { name: "Sunday", meals: [] }
      ]
    };

    setDietPlan(newDietPlan);
    setShoppingList(null);
    setActiveDayIdx(0);
    if (!planStartDate) startPlan();
    setActiveTab('diet');
  };

  const handleGenerateCustomWorkout = () => {
    const newWorkoutPlan = {
      explanation: "This is your custom, self-made workout program.",
      isCustom: true,
      days: [
        { name: "Monday", workout: "", exercises: [] },
        { name: "Tuesday", workout: "", exercises: [] },
        { name: "Wednesday", workout: "", exercises: [] },
        { name: "Thursday", workout: "", exercises: [] },
        { name: "Friday", workout: "", exercises: [] },
        { name: "Saturday", workout: "", exercises: [] },
        { name: "Sunday", workout: "", exercises: [] }
      ]
    };
    setWorkoutPlan(newWorkoutPlan);
    setActiveDayIdx(0);
    if (!planStartDate) startPlan();
    setActiveTab('workout');
  };
  
  const calculateCalories = async () => {
    if (!customMeal.name) {
      alert("Enter what you will eat first!");
      return;
    }
    setIsEstimating(true);
    try {
      const token = localStorage.getItem('token');
      if (!token) {
        alert("🔒 You are not logged in. Please log in again.");
        handleLogout();
        return;
      }
      const res = await fetch('http://localhost:8000/api/estimate/macros', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', 'Authorization': `Bearer ${token}` },
        body: JSON.stringify({ food_description: customMeal.name })
      });
      if (res.ok) {
        const macros = await res.json();
        setCustomMeal(prev => ({
          ...prev,
          calories: macros.calories?.toString() || '0',
          protein: macros.protein?.toString() || '0',
          carbs: macros.carbs?.toString() || '0',
          fat: macros.fat?.toString() || '0'
        }));
      } else if (res.status === 401) {
        alert("🔒 Your login has expired. Please log in again.");
        handleLogout();
      } else {
        alert("Could not estimate macros. Try again or fill in manually.");
      }
    } catch (e) {
      console.error(e);
      alert("Network error during estimation.");
    } finally {
      setIsEstimating(false);
    }
  };

  const addCustomMeal = async (dayIdx) => {
    if (!customMeal.name && entryMethod === 'manual') {
      alert("Fill in name or description before adding.");
      return;
    }
    
    if (entryMethod === 'manual') {
      let finalMacros = {
        calories: parseInt(customMeal.calories) || 0,
        protein: parseInt(customMeal.protein) || 0,
        carbs: parseInt(customMeal.carbs) || 0,
        fat: parseInt(customMeal.fat) || 0
      };

      // Hvis vi redigerer og navnet/beskrivelsen er endret, re-estimer makroer automatisk
      if (editingMeal) {
        const originalMeal = dietPlan.days[editingMeal.dayIdx].meals[editingMeal.mealIdx];
        if (originalMeal.name !== customMeal.name) {
          try {
            setIsEstimating(true);
            const token = localStorage.getItem('token');
            const res = await fetch('http://localhost:8000/api/estimate/macros', {
              method: 'POST',
              headers: { 'Content-Type': 'application/json', 'Authorization': `Bearer ${token}` },
              body: JSON.stringify({ food_description: customMeal.name })
            });
            if (res.ok) {
              const macros = await res.json();
              finalMacros = {
                calories: macros.calories || 0,
                protein: macros.protein || 0,
                carbs: macros.carbs || 0,
                fat: macros.fat || 0
              };
            }
          } catch(e) { console.error('Auto-estimering feilet:', e); }
          finally { setIsEstimating(false); }
        }
      }

      const manualMeal = {
        type: customMeal.type,
        name: customMeal.name,
        macros: finalMacros
      };
      const updatedPlan = JSON.parse(JSON.stringify(dietPlan));
      if (editingMeal) {
        updatedPlan.days[editingMeal.dayIdx].meals[editingMeal.mealIdx] = manualMeal;
      } else {
        updatedPlan.days[dayIdx].meals.push(manualMeal);
      }
      setDietPlan(updatedPlan);

      // Finn neste ledige måltidstype etter at dette måltidet er lagt til
      const ALL_MEAL_TYPES = ['Breakfast', 'Lunch', 'Dinner', 'Evening Meal', 'Snacks'];
      const updatedDay = updatedPlan.days[dayIdx];
      const usedTypes = updatedDay.meals ? updatedDay.meals.map(m => m.type) : [];
      const nextAvailable = ALL_MEAL_TYPES.find(t => t === 'Snacks' || !usedTypes.includes(t)) || 'Snacks';

      setCustomMeal({ type: nextAvailable, name: '', calories: '', protein: '', carbs: '', fat: '' });
      setEditingMeal(null);
    }
  };

  const generateMealSuggestions = async (dayIdx) => {
    const day = dietPlan.days[dayIdx];
    const existingTypes = day.meals ? day.meals.map(m => m.type) : [];
    const ALL_MEAL_TYPES = ['Breakfast', 'Lunch', 'Dinner', 'Evening Meal', 'Snacks'];
    const availableTypes = ALL_MEAL_TYPES.filter(t => t === 'Snacks' || !existingTypes.includes(t));
    const effectiveType = availableTypes.includes(customMeal.type) ? customMeal.type : availableTypes[0];

    setIsMealLoading(true);
    setAiMealSuggestions(null);
    try {
      const token = localStorage.getItem('token');
      const res = await fetch('http://localhost:8000/api/generate/meal_suggestions', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', 'Authorization': `Bearer ${token}` },
        body: JSON.stringify({
          meal_type: effectiveType,
          daily_targets: dietPlan.daily_targets
        })
      });
      
      if (res.ok) {
        const data = await res.json();
        setAiMealSuggestions({ list: data.suggestions, generatedType: effectiveType });
      } else {
        alert("Could not generate suggestions.");
      }
    } catch(e) {
      console.error(e);
      alert("Network error during suggestion generation.");
    } finally {
      setIsMealLoading(false);
    }
  };

  const acceptSuggestion = (suggestion, dayIdx) => {
    // Tving typen til å respektere det vi regnet ut under generering (hindrer stale state bugs)
    const mealToSave = { ...suggestion, type: aiMealSuggestions.generatedType };

    const updatedPlan = JSON.parse(JSON.stringify(dietPlan));
    if (editingMeal) {
      updatedPlan.days[editingMeal.dayIdx].meals[editingMeal.mealIdx] = mealToSave;
    } else {
      updatedPlan.days[dayIdx].meals.push(mealToSave);
    }
    setDietPlan(updatedPlan);
    setAiMealSuggestions(null);
    setEditingMeal(null);
  };

  const deleteMeal = (dayIdx, mealIdx) => {
    if (!window.confirm("Are you sure you want to delete this meal?")) return;
    const updatedPlan = JSON.parse(JSON.stringify(dietPlan));
    updatedPlan.days[dayIdx].meals.splice(mealIdx, 1);
    setDietPlan(updatedPlan);
  };

  const editMeal = (dayIdx, mealIdx) => {
    const meal = dietPlan.days[dayIdx].meals[mealIdx];
    setCustomMeal({
      type: meal.type,
      name: meal.name,
      calories: meal.macros?.calories?.toString() || '',
      protein: meal.macros?.protein?.toString() || '',
      carbs: meal.macros?.carbs?.toString() || '',
      fat: meal.macros?.fat?.toString() || ''
    });
    setEditingMeal({ dayIdx, mealIdx });
    setActiveDayIdx(dayIdx);
    setEntryMethod('manual');
    // Scroll til redigeringsskjemaet etter neste render
    setTimeout(() => {
      const form = document.querySelector('.meal-edit-form');
      if (form) form.scrollIntoView({ behavior: 'smooth', block: 'center' });
    }, 100);
  };

  // Kopier et måltid til en annen dag
  const copyMealToDay = (fromDayIdx, mealIdx) => {
    if (!dietPlan) return;
    const dayNames = dietPlan.days.map((d, i) => `${i + 1}. ${d.name}`);
    const choice = prompt(
      `Kopier "${dietPlan.days[fromDayIdx].meals[mealIdx].name}" til hvilken dag?\n\n` +
      dayNames.map((n, i) => i === fromDayIdx ? `${n} (n\u00e5v\u00e6rende)` : n).join('\n') +
      '\n\nSkriv dagsnummer (1-' + dietPlan.days.length + '):'
    );
    if (!choice) return;
    const targetIdx = parseInt(choice) - 1;
    if (isNaN(targetIdx) || targetIdx < 0 || targetIdx >= dietPlan.days.length) {
      alert('Invalid day number.');
      return;
    }
    const updatedPlan = JSON.parse(JSON.stringify(dietPlan));
    const mealCopy = JSON.parse(JSON.stringify(dietPlan.days[fromDayIdx].meals[mealIdx]));
    updatedPlan.days[targetIdx].meals.push(mealCopy);
    setDietPlan(updatedPlan);
  };

  // Drag & Drop handlers
  const handleDragStart = (dayIdx, mealIdx) => {
    setDraggedMeal({ dayIdx, mealIdx });
  };

  const handleDragOver = (e) => {
    e.preventDefault();
    e.dataTransfer.dropEffect = 'move';
  };

  const handleDrop = (targetDayIdx, e) => {
    e.preventDefault();
    e.currentTarget.style.boxShadow = 'none';
    e.currentTarget.style.borderColor = 'rgba(255,255,255,0.05)';
    if (!draggedMeal || !dietPlan) return;
    const { dayIdx: srcDay, mealIdx: srcMeal } = draggedMeal;
    if (srcDay === targetDayIdx) { setDraggedMeal(null); return; }
    const updatedPlan = JSON.parse(JSON.stringify(dietPlan));
    const [movedMeal] = updatedPlan.days[srcDay].meals.splice(srcMeal, 1);
    updatedPlan.days[targetDayIdx].meals.push(movedMeal);
    setDietPlan(updatedPlan);
    setDraggedMeal(null);
  };

  const handleDragEnd = () => {
    setDraggedMeal(null);
  };

  // === WORKOUT FUNCTIONS ===
  const addCustomExercise = (dayIdx) => {
    if (!customExercise.name) {
      alert('Please enter an exercise name.');
      return;
    }
    const ex = {
      name: customExercise.name,
      sets: parseInt(customExercise.sets) || 3,
      reps: customExercise.reps || '8-12'
    };
    const updatedPlan = JSON.parse(JSON.stringify(workoutPlan));
    if (!updatedPlan.days[dayIdx].exercises) updatedPlan.days[dayIdx].exercises = [];
    if (editingExercise) {
      updatedPlan.days[editingExercise.dayIdx].exercises[editingExercise.exIdx] = ex;
    } else {
      updatedPlan.days[dayIdx].exercises.push(ex);
    }
    setWorkoutPlan(updatedPlan);
    setCustomExercise({ name: '', sets: '', reps: '' });
    setEditingExercise(null);
  };

  const deleteExercise = (dayIdx, exIdx) => {
    if (!window.confirm('Delete this exercise?')) return;
    const updatedPlan = JSON.parse(JSON.stringify(workoutPlan));
    updatedPlan.days[dayIdx].exercises.splice(exIdx, 1);
    setWorkoutPlan(updatedPlan);
  };

  const editExercise = (dayIdx, exIdx) => {
    const ex = workoutPlan.days[dayIdx].exercises[exIdx];
    setCustomExercise({ name: ex.name, sets: ex.sets?.toString() || '3', reps: ex.reps?.toString() || '8-12' });
    setEditingExercise({ dayIdx, exIdx });
    setActiveDayIdx(dayIdx);
    setTimeout(() => {
      const form = document.querySelector('.exercise-edit-form');
      if (form) form.scrollIntoView({ behavior: 'smooth', block: 'center' });
    }, 100);
  };

  const copyExerciseToDay = (fromDayIdx, exIdx) => {
    if (!workoutPlan) return;
    const dayNames = workoutPlan.days.map((d, i) => `${i + 1}. ${d.name}`);
    const choice = prompt(
      `Kopier "${workoutPlan.days[fromDayIdx].exercises[exIdx].name}" til hvilken dag?\n\n` +
      dayNames.join('\n') + '\n\nSkriv dagsnummer (1-' + workoutPlan.days.length + '):'
    );
    if (!choice) return;
    const targetIdx = parseInt(choice) - 1;
    if (isNaN(targetIdx) || targetIdx < 0 || targetIdx >= workoutPlan.days.length) {
      alert('Invalid day number.');
      return;
    }
    const updatedPlan = JSON.parse(JSON.stringify(workoutPlan));
    if (!updatedPlan.days[targetIdx].exercises) updatedPlan.days[targetIdx].exercises = [];
    const exCopy = JSON.parse(JSON.stringify(workoutPlan.days[fromDayIdx].exercises[exIdx]));
    updatedPlan.days[targetIdx].exercises.push(exCopy);
    setWorkoutPlan(updatedPlan);
  };

  const handleExerciseDragStart = (dayIdx, exIdx) => {
    setDraggedExercise({ dayIdx, exIdx });
  };

  const handleExerciseDragEnd = () => {
    setDraggedExercise(null);
  };

  const handleExerciseDrop = (targetDayIdx, e) => {
    e.preventDefault();
    e.currentTarget.style.boxShadow = 'none';
    e.currentTarget.style.borderColor = 'rgba(255,255,255,0.05)';
    if (!draggedExercise || !workoutPlan) return;
    const { dayIdx: srcDay, exIdx: srcEx } = draggedExercise;
    if (srcDay === targetDayIdx) { setDraggedExercise(null); return; }
    const updatedPlan = JSON.parse(JSON.stringify(workoutPlan));
    const [movedEx] = updatedPlan.days[srcDay].exercises.splice(srcEx, 1);
    if (!updatedPlan.days[targetDayIdx].exercises) updatedPlan.days[targetDayIdx].exercises = [];
    updatedPlan.days[targetDayIdx].exercises.push(movedEx);
    setWorkoutPlan(updatedPlan);
    setDraggedExercise(null);
  };

  const generateExerciseSuggestions = async (dayIdx) => {
    setIsExerciseLoading(true);
    setAiExerciseSuggestions(null);
    try {
      const token = localStorage.getItem('token');
      const res = await fetch('http://localhost:8000/api/generate/exercise_suggestions', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', 'Authorization': `Bearer ${token}` },
        body: JSON.stringify({
          muscle_group: selectedMuscleGroup,
          level: formData.level,
          existing_exercises: workoutPlan.days[dayIdx]?.exercises?.map(e => e.name) || []
        })
      });
      if (res.ok) {
        const data = await res.json();
        setAiExerciseSuggestions({ list: data.suggestions, muscleGroup: selectedMuscleGroup });
      } else {
        alert('Could not generate exercise suggestions.');
      }
    } catch(e) {
      console.error(e);
      alert('Network error during exercise suggestion generation.');
    } finally {
      setIsExerciseLoading(false);
    }
  };

  const acceptExerciseSuggestion = (suggestion, dayIdx) => {
    const ex = {
      name: suggestion.name,
      sets: parseInt(suggestion.sets) || 3,
      reps: suggestion.reps || '8-12'
    };
    const updatedPlan = JSON.parse(JSON.stringify(workoutPlan));
    if (!updatedPlan.days[dayIdx].exercises) updatedPlan.days[dayIdx].exercises = [];
    if (editingExercise) {
      updatedPlan.days[editingExercise.dayIdx].exercises[editingExercise.exIdx] = ex;
      setEditingExercise(null);
    } else {
      updatedPlan.days[dayIdx].exercises.push(ex);
    }
    // Oppdater dagens fokus/workout label til muskelgruppen
    if (!updatedPlan.days[dayIdx].workout || updatedPlan.days[dayIdx].workout === '') {
      updatedPlan.days[dayIdx].workout = aiExerciseSuggestions.muscleGroup;
    }
    setWorkoutPlan(updatedPlan);
    // Marker denne øvelsen som lagt til (behold forslagene synlige)
    setAiExerciseSuggestions(prev => ({
      ...prev,
      added: [...(prev.added || []), suggestion.name]
    }));
  };


  const handleTabChange = (newTab) => {
     const hasPlan = planStartDate || localStorage.getItem('fitpal_plan_start');
     if (hasPlan) {
       // Treningsplan inkluderes nå i full_plan, men fallback for eldre planer
       if (newTab === 'workout' && !workoutPlan && !isWorkoutLoading && (pendingWorkoutGeneration || (dietPlan && !dietPlan.isCustom))) {
           setPendingWorkoutGeneration(false);
           fetchWorkoutPlan();
       }
     }
     // Shopping list: always re-generate from the current diet plan when opening
     // the tab. It's a cheap local (no-AI) computation, so we never want a stale
     // cached list — any cached value just shows instantly while the fresh one loads.
     if (newTab === 'shopping' && dietPlan && !isShoppingLoading) {
         fetchShoppingList();
     }
     if (newTab === 'archive') {
         fetchArchive();
     }
     setActiveTab(newTab);
     setPreviewPlan(null);
  };

  const performBloodTestAnalysis = async (fileObj, loaderSetser) => {
     loaderSetser(true);
     try {
        const token = localStorage.getItem('token');
        const formDataPayload = new FormData();
        formDataPayload.append('file', fileObj);
        
        const response = await fetch('http://localhost:8000/api/analyze/blood_test', {
           method: 'POST',
           headers: { 'Authorization': `Bearer ${token}` },
           body: formDataPayload
        });
        
        if (!response.ok) {
           const errText = await response.text();
           throw new Error('Upload failed: ' + errText);
        }
        
        const data = await response.json();
        const summary = data.summary;
        
        setFormData(prev => ({ ...prev, blood_test_summary: summary }));
        return summary;
     } catch (err) {
        alert("An error occurred during interpretation of the document: " + err.message);
        loaderSetser(false);
        return null;
     }
  };

  const handleBloodTestSubmit = async () => {
     if (!bloodTestFile) return;
     
     const summary = await performBloodTestAnalysis(bloodTestFile, setIsAnalyzingBloodTest);
     if (summary) {
        // Start diett-generering med en gang
        try {
           setIsAnalyzingBloodTest(false); // Slå av loaderen her uansett hva
           await handleGenerateDiet(summary);
        } catch (dietErr) {
           console.error(dietErr);
        }
     }
  };

  // ===== DOKUMENTHÅNDTERING =====
  const fetchDocuments = async () => {
    try {
      const token = localStorage.getItem('token');
      const res = await fetch('http://localhost:8000/api/documents', {
        headers: { 'Authorization': `Bearer ${token}` }
      });
      if (res.ok) {
        const docs = await res.json();
        setUserDocuments(docs);
      }
    } catch (err) {
      console.error('Error fetching documents:', err);
    }
  };

  const handleDocUpload = async (fileObj) => {
    if (!fileObj) return;
    setIsUploadingDoc(true);
    try {
      const token = localStorage.getItem('token');
      const formDataPayload = new FormData();
      formDataPayload.append('file', fileObj);
      
      const res = await fetch(`http://localhost:8000/api/documents/upload?doc_type=${selectedDocType}`, {
        method: 'POST',
        headers: { 'Authorization': `Bearer ${token}` },
        body: formDataPayload
      });
      
      if (!res.ok) {
        const err = await res.text();
        throw new Error(err);
      }
      
      const newDoc = await res.json();
      setUserDocuments(prev => [newDoc, ...prev]);
      alert('✅ Document analyzed and saved!');
    } catch (err) {
      alert('Error uploading: ' + err.message);
    } finally {
      setIsUploadingDoc(false);
    }
  };

  const handleDocDelete = async (docId) => {
    if (!confirm('Delete this document?')) return;
    try {
      const token = localStorage.getItem('token');
      await fetch(`http://localhost:8000/api/documents/${docId}`, {
        method: 'DELETE',
        headers: { 'Authorization': `Bearer ${token}` }
      });
      setUserDocuments(prev => prev.filter(d => d.id !== docId));
    } catch (err) {
      console.error('Deletion failed:', err);
    }
  };

  // Hent dokumenter ved oppstart
  useEffect(() => {
    const token = localStorage.getItem('token');
    if (token) fetchDocuments();
  }, []);

  // Gjenbrukbar komponent som vises på alle faner når profil ikke er utfylt
  const ProfileRequiredMessage = () => (
    <div className="glass-panel plan-container">
      <div style={{textAlign: 'center', padding: '4rem 2rem'}}>
        <span style={{fontSize: '4rem', display: 'block', marginBottom: '1.5rem'}}>📋</span>
        <h3 style={{fontSize: '1.5rem', marginBottom: '0.8rem', color: 'white'}}>Fill out your profile first!</h3>
        <p style={{color: 'var(--text-secondary)', marginBottom: '2rem', maxWidth: '450px', margin: '0 auto 2rem', lineHeight: '1.6'}}>
          You must fill out your profile and create a plan (AI or manual) before using this tab.
        </p>
        <button 
          className="generate-btn" 
          onClick={() => setActiveTab('profile')} 
          style={{margin: '0 auto', maxWidth: '300px', padding: '1rem 2rem', fontSize: '1.1rem', background: 'linear-gradient(45deg, #4fc3f7, #2196f3)', border: 'none', color: 'white', fontWeight: 'bold'}}
        >
          📝 Go to Profile
        </button>
      </div>
    </div>
  );

  return (
    <div className="app-container">
      {isCompensating && (
        <div style={{position: 'fixed', top: 0, left: 0, right: 0, bottom: 0, zIndex: 9999, backgroundColor: 'rgba(0,0,0,0.85)', backdropFilter: 'blur(10px)', display: 'flex', flexDirection: 'column', alignItems: 'center', justifyContent: 'center'}}>
          <span className="loader" style={{width: 70, height: 70}}></span>
          <h2 style={{color: 'white', marginTop: '2rem'}}>🤖 Llama Thinking in progress...</h2>
          <p style={{color: '#81c784', fontWeight: '500', marginTop: '0.5rem', fontSize: '1.1rem'}}>Compensating and deleting future calories to save your weekly average!</p>
        </div>
      )}

      {/* MODAL FOR ARKIV-PREVIEW */}
      {previewPlan && (
        <div style={{position: 'fixed', top: 0, left: 0, right: 0, bottom: 0, zIndex: 10000, backgroundColor: 'rgba(0,0,0,0.85)', backdropFilter: 'blur(10px)', display: 'flex', flexDirection: 'column', alignItems: 'center', padding: '2rem', overflowY: 'auto'}}>
          <div ref={printRef} id="plan-content-to-export" style={{width: '100%', maxWidth: '800px', background: 'var(--bg-card)', color: '#f0f6fc', padding: '2rem', borderRadius: '16px', border: '1px solid rgba(255,255,255,0.1)'}}>
            <div style={{display: 'flex', justifyContent: 'space-between', alignItems: 'center', borderBottom: '1px solid rgba(255,255,255,0.1)', paddingBottom: '1rem', marginBottom: '1.5rem'}}>
              <h2 style={{margin: 0, color: '#00d2ff'}}>📖 {previewPlan.title}</h2>
              <div data-html2canvas-ignore="true" style={{display: 'flex', gap: '0.8rem'}}>
                <button className="generate-btn" style={{width: 'auto', padding: '0.5rem 1rem', background: 'rgba(79, 195, 247, 0.1)', color: '#4fc3f7', border: '1px solid #4fc3f7', margin: 0}} onClick={handleExportPDF}>Export PDF</button>
                <button className="generate-btn" style={{width: 'auto', padding: '0.5rem 1rem', background: 'rgba(255,140,105,0.1)', color: '#ff8c69', border: '1px solid #ff8c69', margin: 0}} onClick={() => setPreviewPlan(null)}>Close</button>
              </div>
            </div>

            <div style={{display: "flex", flexDirection: "column", gap: "1.5rem"}}>
               {/* Hvis det er en diett */}
               {previewPlan.plan_type === 'diet' && previewPlan.plan_data.days && previewPlan.plan_data.days.map((day, dIdx) => (
                  <div key={dIdx} className="day-card" style={{background: 'rgba(255,255,255,0.02)', padding: '1.5rem', borderRadius: '16px', border: '1px solid rgba(255,255,255,0.05)'}}>
                      <div className="day-header" style={{fontSize: '1.2rem', marginBottom: '1rem'}}>{day.name}</div>
                      {day.meals && day.meals.map((meal, mIdx) => (
                          <div key={mIdx} className="print-meal" style={{background: 'rgba(0,0,0,0.2)', padding: '1rem', borderRadius: '8px', marginBottom: '0.5rem', display: 'flex', flexDirection: 'column', gap: '0.8rem'}}>
                             <div style={{display: 'flex', justifyContent: 'space-between', alignItems: 'center'}}>
                               <div style={{display: 'flex', alignItems: 'center', gap: '0.8rem'}}>
                                 {(meal.image || meal.video) && (
                                   <div style={{width: '32px', height: '32px', borderRadius: '6px', overflow: 'hidden', background: 'rgba(255,255,255,0.1)', display: 'flex', alignItems: 'center', justifyContent: 'center', flexShrink: 0}}>
                                     {meal.image ? (
                                       <img src={meal.image} alt={meal.name} style={{width: '100%', height: '100%', objectFit: 'cover'}} />
                                     ) : (
                                       <span style={{fontSize: '1rem'}}>🎥</span>
                                     )}
                                   </div>
                                 )}
                                 <div><strong>{meal.type}:</strong> {meal.name}</div>
                               </div>
                               {meal.macros && (
                                  <div style={{display: 'flex', gap: '0.5rem', flexWrap: 'wrap', justifyContent: 'flex-end'}}>
                                    <span style={{color: '#ff8c69', fontSize: '0.85rem', background: 'rgba(255,140,105,0.1)', padding: '0.2rem 0.5rem', borderRadius: '4px'}}>{meal.macros.calories} kcal</span>
                                    <span style={{color: '#81c784', fontSize: '0.85rem', background: 'rgba(129,199,132,0.1)', padding: '0.2rem 0.5rem', borderRadius: '4px'}}>{meal.macros.protein}g P</span>
                                    <span style={{color: '#4fc3f7', fontSize: '0.85rem', background: 'rgba(79,195,247,0.1)', padding: '0.2rem 0.5rem', borderRadius: '4px'}}>{meal.macros.carbs}g C</span>
                                    <span style={{color: '#ffd54f', fontSize: '0.85rem', background: 'rgba(255,213,79,0.1)', padding: '0.2rem 0.5rem', borderRadius: '4px'}}>{meal.macros.fat}g F</span>
                                  </div>
                               )}
                             </div>
                             {(meal.ingredients || meal.recipe || meal.prep) && (
                                <div style={{marginLeft: '2.5rem', padding: '0.8rem', background: 'rgba(0,0,0,0.2)', borderRadius: '8px', borderLeft: '3px solid var(--primary-color)'}}>
                                   {meal.recipe && <p style={{margin: '0 0 0.8rem 0', fontStyle: 'italic', fontSize: '0.9rem', color: '#f0f6fc'}}>{meal.recipe}</p>}
                                   {meal.ingredients && meal.ingredients.length > 0 && (
                                     <ul style={{margin: 0, padding: 0, listStyle: 'none', display: 'flex', flexDirection: 'column', gap: '0.4rem'}}>
                                       {meal.ingredients.map((ing, iIdx) => (
                                         <li key={iIdx} style={{color: '#f0f6fc', fontSize: '0.9rem'}}>
                                           <span style={{color: '#00d2ff', fontWeight: 'bold'}}>{ing.amount}{ing.unit} </span>
                                           {ing.name}
                                         </li>
                                       ))}
                                     </ul>
                                   )}
                                </div>
                             )}
                          </div>
                       ))}
                  </div>
               ))}

               {/* Husk det er en trening */}
               {previewPlan.plan_type === 'workout' && previewPlan.plan_data.days && previewPlan.plan_data.days.map((day, dIdx) => (
                  <div key={dIdx} className="day-card" style={{background: 'rgba(255,255,255,0.02)', padding: '1.5rem', borderRadius: '16px', border: '1px solid rgba(255,255,255,0.05)'}}>
                      <div className="day-header" style={{fontSize: '1.2rem', marginBottom: '1rem'}}>{day.name}</div>
                      <p style={{color: '#00d2ff'}}>{day.workout}</p>
                      {day.exercises && day.exercises.map((ex, mIdx) => (
                          <div key={mIdx} className="print-meal" style={{background: 'rgba(0,0,0,0.2)', padding: '1rem', borderRadius: '8px', marginBottom: '0.5rem', display: 'flex', justifyContent: 'space-between', alignItems: 'center'}}>
                             <div style={{display: 'flex', alignItems: 'center', gap: '0.8rem'}}>
                               <span>{ex.name}</span>
                             </div>
                             <span style={{color: '#4fc3f7'}}>{ex.sets} sets × {ex.reps}</span>
                          </div>
                   ))}
                  </div>
               ))}
            </div>
          </div>
        </div>
      )}


      <header className="header" style={{ position: 'relative', marginBottom: '1.5rem' }}>
        <button 
          onClick={handleLogout}
          style={{ position: 'absolute', top: 0, right: 0, background: 'rgba(255,255,255,0.1)', border: '1px solid rgba(255,255,255,0.2)', color: 'white', padding: '0.6rem 1.2rem', borderRadius: '12px', cursor: 'pointer' }}
        >
          Log Out
        </button>
        <h1 className="title" style={{fontSize: '2.5rem', marginBottom: '0.5rem'}}>FitPal AI</h1>
        <p className="subtitle" style={{marginBottom: 0}}>Your dynamic partner for uncompromising results</p>
      </header>

      <div className="tabs-container" style={{flexWrap: 'wrap'}}>
        <button className={`tab-btn ${activeTab === 'profile' ? 'active' : ''}`} onClick={() => handleTabChange('profile')}>📝 Profile</button>
        <button className={`tab-btn ${activeTab === 'diet' ? 'active' : ''}`} onClick={() => handleTabChange('diet')}>🍏 Diet</button>
        <button className={`tab-btn ${activeTab === 'workout' ? 'active' : ''}`} onClick={() => handleTabChange('workout')}>🏋️ Workout</button>
        <button className={`tab-btn ${activeTab === 'shopping' ? 'active' : ''}`} onClick={() => handleTabChange('shopping')}>🛒 Shopping List</button>
        <button className={`tab-btn ${activeTab === 'progress' ? 'active' : ''}`} onClick={() => handleTabChange('progress')}>📈 Progress</button>
        <button className={`tab-btn ${activeTab === 'archive' ? 'active' : ''}`} onClick={() => handleTabChange('archive')} style={{boxShadow: activeTab === 'archive' ? '0 4px 15px rgba(255,213,79,0.3)' : 'none'}}>🗄️ Archive</button>
      </div>

      {/* UKE-INDIKATOR */}
      {planActive && (
        <div style={{display: 'flex', justifyContent: 'center', alignItems: 'center', gap: '1rem', padding: '0.8rem 1.5rem', background: 'rgba(79, 195, 247, 0.08)', borderRadius: '12px', border: '1px solid rgba(79, 195, 247, 0.2)', marginBottom: '0.5rem'}}>
          <span style={{fontSize: '1.1rem', fontWeight: 'bold', color: '#4fc3f7'}}>📅 Week {currentWeek} of {totalWeeks}</span>
          <div style={{flex: 1, maxWidth: '300px', height: '8px', background: 'rgba(255,255,255,0.1)', borderRadius: '4px', overflow: 'hidden'}}>
            <div style={{width: `${(currentWeek / totalWeeks) * 100}%`, height: '100%', background: 'linear-gradient(90deg, #4fc3f7, #2196f3)', borderRadius: '4px', transition: 'width 0.3s'}}></div>
          </div>
          <span style={{fontSize: '0.85rem', color: 'var(--text-secondary)'}}>{totalWeeks - currentWeek} weeks left</span>
        </div>
      )}
      {planExpired && (
        <div style={{display: 'flex', justifyContent: 'center', alignItems: 'center', gap: '1rem', padding: '0.8rem 1.5rem', background: 'rgba(255, 213, 79, 0.08)', borderRadius: '12px', border: '1px solid rgba(255, 213, 79, 0.3)', marginBottom: '0.5rem'}}>
          <span style={{fontSize: '1rem', color: '#ffd54f'}}>🎉 Planen din på {totalWeeks} weeks is completed! Fill out the profile again to set new goals.</span>
          <button onClick={resetPlan} style={{padding: '0.5rem 1rem', background: 'linear-gradient(45deg, #ffd54f, #ffb300)', color: '#1a1a2e', border: 'none', borderRadius: '8px', cursor: 'pointer', fontWeight: 'bold', fontSize: '0.85rem', whiteSpace: 'nowrap'}}>🔄 Ny Plan</button>
        </div>
      )}

      <div className="tab-content">
        {/* SIDE 1: PROFILE — Chat-First Layout */}
        {activeTab === 'profile' && (
          <div className="glass-panel profile-panel">

            {/* LOCKED STATE: Profile is locked during active plan */}
            {planActive && (
              <div style={{textAlign: 'center', padding: '1rem'}}>
                <div style={{display: 'flex', alignItems: 'center', justifyContent: 'center', gap: '1rem', marginBottom: '1rem'}}>
                  <span style={{fontSize: '2rem'}}>🔒</span>
                  <div>
                    <p style={{color: '#81c784', fontSize: '1.2rem', margin: 0, fontWeight: 'bold'}}>Profile Locked – Week {currentWeek} of {totalWeeks}</p>
                    <p style={{color: 'var(--text-secondary)', margin: '0.3rem 0 0', fontSize: '0.9rem'}}>Your profile is locked to your {totalWeeks}-week plan. Create new weekly plans via the Diet and Workout tabs.</p>
                  </div>
                </div>
                <div style={{width: '100%', height: '10px', background: 'rgba(255,255,255,0.1)', borderRadius: '5px', overflow: 'hidden', marginBottom: '1rem'}}>
                  <div style={{width: `${(currentWeek / totalWeeks) * 100}%`, height: '100%', background: 'linear-gradient(90deg, #81c784, #4caf50)', borderRadius: '5px', transition: 'width 0.3s'}}></div>
                </div>
                <button onClick={resetPlan} style={{padding: '0.7rem 1.5rem', background: 'rgba(255, 82, 82, 0.1)', border: '1px solid rgba(255, 82, 82, 0.3)', color: '#ff5252', borderRadius: '10px', cursor: 'pointer', fontSize: '0.9rem'}}>
                  🔄 Start Over (New Profile & New Goals)
                </button>
              </div>
            )}

            {/* EXPIRED STATE */}
            {planExpired && (
              <div style={{textAlign: 'center', padding: '1.5rem', background: 'rgba(255, 213, 79, 0.08)', borderRadius: '16px', border: '1px solid rgba(255, 213, 79, 0.3)', marginBottom: '1.5rem'}}>
                <p style={{color: '#ffd54f', fontSize: '1.2rem', marginBottom: '1rem', fontWeight: 'bold'}}>🎉 Congratulations! Your plan of {totalWeeks} weeks is completed!</p>
                <button onClick={resetPlan} className="action-btn action-btn-primary" style={{maxWidth: '300px', margin: '0 auto'}}>
                  🚀 Start New Plan With New Goals
                </button>
              </div>
            )}

            {/* SETUP STATE: Full-width stepper chat */}
            {!planActive && profileHydrated && (
              <>
                <ProfileChat
                  key={chatSessionId}
                  profile={formData}
                  onFieldsExtracted={handleFieldsExtracted}
                  onProfileComplete={handleProfileComplete}
                  userName={userName}
                  currentWeek={currentWeek}
                  isReturningUser={isReturningUser}
                  isLoading={isDietLoading || isWorkoutLoading}
                  onGenerateAI={(latestProfile) => {
                    setPendingWorkoutGeneration(true);
                    const prefs = profilePreferences || userPreferences || '';
                    handleGenerateDiet(null, false, prefs, latestProfile);
                  }}
                  onBuildOwn={() => {
                    handleGenerateCustomDiet();
                    handleGenerateCustomWorkout();
                  }}
                  onUploadDocs={() => document.getElementById('profileDocUpload')?.click()}
                />
                {/* Hidden file input */}
                <input 
                  type="file" id="profileDocUpload"
                  accept="image/*,application/pdf,.doc,.docx,.txt"
                  style={{ display: 'none' }}
                  onChange={(e) => {
                    if (e.target.files && e.target.files.length > 0) {
                      handleDocUpload(e.target.files[0]);
                      e.target.value = '';
                    }
                  }}
                />
                <div style={{textAlign: 'center', marginTop: '1.5rem'}}>
                  <button 
                    onClick={resetPlan}
                    style={{
                      background: 'transparent',
                      border: '1.5px solid rgba(0, 210, 255, 0.5)',
                      color: 'white',
                      cursor: 'pointer',
                      fontSize: '0.85rem',
                      fontWeight: '500',
                      padding: '0.6rem 1.5rem',
                      borderRadius: '30px',
                      letterSpacing: '0.3px',
                      transition: 'all 0.3s ease'
                    }}
                    onMouseEnter={e => { e.target.style.background = 'rgba(0, 210, 255, 0.15)'; e.target.style.borderColor = 'rgba(0, 210, 255, 0.8)'; e.target.style.boxShadow = '0 0 15px rgba(0, 210, 255, 0.2)'; }}
                    onMouseLeave={e => { e.target.style.background = 'transparent'; e.target.style.borderColor = 'rgba(0, 210, 255, 0.5)'; e.target.style.boxShadow = 'none'; }}
                  >
                    🔄 Start fresh with new goals
                  </button>
                </div>
              </>
            )}

          </div>
        )}




        {/* SIDE 2: KOSTHOLD (DIET) */}
        {activeTab === 'diet' && (
          !(planStartDate || localStorage.getItem('fitpal_plan_start')) && !isDietLoading && generationMode !== 'diet' ? <ProfileRequiredMessage /> : (
          <div className="glass-panel plan-container">
            {isDietLoading && !dietPlan ? (
               <div style={{textAlign: 'center', padding: '5rem'}}>
                  <span className="loader" style={{width: 50, height: 50, display: 'inline-block'}}></span>
                  <p style={{marginTop: '1rem'}}>Loading startcode and connecting to AI Stream...</p>
               </div>
            ) : !dietPlan ? (
              <div style={{textAlign: 'center', margin: '3rem 0'}}>
                <h3 style={{fontSize: '1.5rem', marginBottom: '0.5rem'}}>🍏 No Diet Plan Generated</h3>
                <p style={{color: 'var(--text-secondary)', marginBottom: '2rem', maxWidth: '500px', margin: '0 auto 2rem'}}>Your plan is automatically generated when you complete your profile. If you want a new plan, simply ask the AI in the Profile tab!</p>
              </div>
            ) : (
              <>
                {isDietLoading && (
                  <div style={{display: 'flex', alignItems: 'center', gap: '0.8rem', background: 'rgba(255,140,105,0.1)', padding: '0.8rem 1.2rem', borderRadius: '12px', border: '1px solid rgba(255,140,105,0.3)', marginBottom: '1.5rem'}}>
                    <span className="loader" style={{width: 20, height: 20, borderWidth: '3px'}}></span>
                    <span style={{color: '#ff8c69', fontWeight: 'bold'}}>AI is updating your diet plan live...</span>
                  </div>
                )}
                <h2 className="section-title">🍏 Your Custom Diet Plan</h2>
                <p style={{marginBottom: "0.5rem", color: "var(--text-secondary)", lineHeight: "1.6"}}>{dietPlan.explanation}</p>
                {dietPlan.time_estimate && (
                  <p style={{marginBottom: "2rem", color: "#81c784", fontWeight: "600"}}>⏳ Estimated Target Deadline: {dietPlan.time_estimate}</p>
                )}

                {formData.blood_test_summary && (
                  <div style={{ padding: '1.5rem', background: 'rgba(255, 82, 82, 0.05)', borderLeft: '4px solid #ff5252', borderRadius: '0 12px 12px 0', marginBottom: '2rem' }}>
                    <h3 style={{ display: 'flex', alignItems: 'center', gap: '0.5rem', color: '#ff5252', marginBottom: '0.8rem', fontSize: '1.2rem' }}>
                      🩸 Clinical Document Insights Used
                    </h3>
                    <p style={{ color: 'var(--text-secondary)', lineHeight: '1.6', whiteSpace: 'pre-wrap' }}>
                      {formData.blood_test_summary}
                    </p>
                  </div>
                )}

                {dietPlan.medical_considerations && dietPlan.medical_considerations.length > 0 && (
                  <div style={{ padding: '1.5rem', background: 'rgba(79, 195, 247, 0.05)', borderLeft: '4px solid #4fc3f7', borderRadius: '0 12px 12px 0', marginBottom: '2rem' }}>
                    <h3 style={{ display: 'flex', alignItems: 'center', gap: '0.5rem', color: '#4fc3f7', marginBottom: '0.8rem', fontSize: '1.2rem' }}>
                      📋 Medisinske Hensyn Tatt Av AI (Dokumenter)
                    </h3>
                    <ul style={{ color: 'var(--text-secondary)', lineHeight: '1.6', paddingLeft: '1.5rem', margin: 0 }}>
                      {dietPlan.medical_considerations.map((consideration, idx) => (
                        <li key={idx} style={{ marginBottom: '0.5rem' }}>{consideration}</li>
                      ))}
                    </ul>
                  </div>
                )}

                {dietPlan.daily_targets && (
                  <div className="daily-targets-banner" style={{marginBottom: '2rem'}}>
                    <h3 style={{marginBottom: '1rem', color: '#ff8c69'}}>🎯 Daily Target Goal (Must follow for optimal effect)</h3>
                    <div className="target-grid" style={{display: 'flex', gap: '1rem', flexWrap: 'wrap'}}>
                      <div className="target-item target-kcal" style={{flex: 1, minWidth: '150px', textAlign: 'center', padding: '1rem', background: 'rgba(255,140,105,0.1)', border: '1px solid rgba(255,140,105,0.3)', borderRadius: '12px'}}>🔥 {dietPlan.daily_targets.calories} kcal</div>
                      <div className="target-item target-pro" style={{flex: 1, minWidth: '150px', textAlign: 'center', padding: '1rem', background: 'rgba(129,199,132,0.1)', border: '1px solid rgba(129,199,132,0.3)', borderRadius: '12px'}}>🥩 {dietPlan.daily_targets.protein}g Protein</div>
                      <div className="target-item target-carb" style={{flex: 1, minWidth: '150px', textAlign: 'center', padding: '1rem', background: 'rgba(79,195,247,0.1)', border: '1px solid rgba(79,195,247,0.3)', borderRadius: '12px'}}>🌾 {dietPlan.daily_targets.carbs}g Carbs</div>
                      <div className="target-item target-fat" style={{flex: 1, minWidth: '150px', textAlign: 'center', padding: '1rem', background: 'rgba(255,213,79,0.1)', border: '1px solid rgba(255,213,79,0.3)', borderRadius: '12px'}}>🥑 {dietPlan.daily_targets.fat}g Fat</div>
                    </div>
                  </div>
                )}

                <div className="day-selector-container">
              {dietPlan.days.map((day, i) => (
                <button 
                  key={i} 
                  onClick={() => setActiveDayIdx(i)}
                  className={`day-selector-btn ${i === activeDayIdx ? 'active' : ''}`}
                  style={{
                     padding: '0.8rem 1.4rem',
                     borderRadius: '12px',
                     border: 'none',
                     background: i === activeDayIdx ? 'linear-gradient(45deg, #ff8c69, #ff5252)' : 'rgba(255,255,255,0.05)',
                     color: i === activeDayIdx ? 'white' : 'var(--text-secondary)',
                     cursor: 'pointer',
                     fontWeight: i === activeDayIdx ? 'bold' : 'normal',
                     transition: 'all 0.2s',
                     fontSize: '1rem'
                  }}
                >
                  {day.name.substring(0, 3)} {day.meals && day.meals.length > 0 ? '✓' : ''}
                </button>
              ))}
            </div>

                <div style={{display: "flex", flexDirection: "column", gap: "1.5rem"}}>
                  {(() => {
                    const dayIdx = (dietPlan.days && dietPlan.days[activeDayIdx]) ? activeDayIdx : 0;
                    const day = dietPlan.days ? dietPlan.days[dayIdx] : null;

                    if (!day) return null;

                    let cKcal = 0; let cPro = 0; let cCarb = 0; let cFat = 0;
                    if (day.meals) {
                        day.meals.forEach((meal, mealIdx) => {
                            if (checkedMeals[`${dayIdx}-${mealIdx}`] && meal.macros) {
                                cKcal += meal.macros.calories || 0;
                                cPro += meal.macros.protein || 0;
                                cCarb += meal.macros.carbs || 0;
                                cFat += meal.macros.fat || 0;
                            }
                        });
                    }
                    const tKcal = dietPlan.daily_targets?.calories || 2000;
                    const progressPct = Math.min(100, (cKcal / tKcal) * 100);

                    const ALL_MEAL_TYPES = ['Breakfast', 'Lunch', 'Dinner', 'Evening Meal', 'Snacks'];
                    const existingTypes = day.meals ? day.meals.map(m => m.type) : [];
                    const availableTypes = ALL_MEAL_TYPES.filter(type => 
                      type === 'Snacks' || !existingTypes.includes(type)
                    );

                    // Synkroniser customMeal.type med tilgjengelige typer
                    // Hvis valgt type ikke lenger er tilgjengelig, bytt til første ledige
                    if (availableTypes.length > 0 && !availableTypes.includes(customMeal.type)) {
                      // Bruk setTimeout for å unngå state-oppdatering under rendering
                      Promise.resolve().then(() => setCustomMeal(prev => ({...prev, type: availableTypes[0]})));
                    }

                    return (
                    <div key={dayIdx} className="day-card" onDragOver={handleDragOver} onDrop={(e) => handleDrop(dayIdx, e)} onDragEnter={(e) => { e.preventDefault(); e.currentTarget.style.boxShadow = '0 0 20px rgba(79, 195, 247, 0.4)'; e.currentTarget.style.borderColor = 'rgba(79, 195, 247, 0.5)'; }} onDragLeave={(e) => { e.currentTarget.style.boxShadow = 'none'; e.currentTarget.style.borderColor = 'rgba(255,255,255,0.05)'; }} style={{background: 'rgba(255,255,255,0.02)', padding: '1.5rem', borderRadius: '16px', border: '1px solid rgba(255,255,255,0.05)', transition: 'box-shadow 0.2s, border-color 0.2s'}}>
                      <div className="day-header" style={{fontSize: '1.4rem', borderBottom: '1px solid rgba(255,255,255,0.1)', paddingBottom: '0.5rem', marginBottom: '1.5rem'}}>{day.name}</div>
                      
                      <div className="daily-progress-container" style={{marginBottom: '1.5rem'}}>
                        <p className="progress-title" style={{display: 'flex', justifyContent: 'space-between', marginBottom: '0.5rem', fontSize: '1rem', color: 'var(--text-primary)', fontWeight: 'bold'}}>
                          <span>🔥 Consumed today ({day.name})</span>
                          <span>{cKcal} / {tKcal} kcal eaten</span>
                        </p>
                        <div className="progress-track" style={{height: '10px', background: 'rgba(0,0,0,0.5)', borderRadius: '5px', overflow: 'hidden'}}><div className="progress-fill" style={{width: `${progressPct}%`, height: '100%', background: 'linear-gradient(90deg, #ff8c69, #ff5252)', transition: 'width 0.3s ease'}}></div></div>
                        
                        <div style={{display: 'flex', gap: '1rem', marginTop: '0.8rem'}}>
                          <div style={{flex: 1, background: 'rgba(129,199,132,0.1)', border: '1px solid rgba(129,199,132,0.3)', borderRadius: '8px', padding: '0.6rem', textAlign: 'center'}}>
                            <div style={{fontSize: '0.8rem', color: 'var(--text-secondary)', marginBottom: '0.2rem'}}>🥩 Protein</div>
                            <div style={{fontWeight: 'bold', color: '#81c784'}}>{cPro} / {dietPlan.daily_targets?.protein || '?'}g</div>
                          </div>
                          <div style={{flex: 1, background: 'rgba(79,195,247,0.1)', border: '1px solid rgba(79,195,247,0.3)', borderRadius: '8px', padding: '0.6rem', textAlign: 'center'}}>
                            <div style={{fontSize: '0.8rem', color: 'var(--text-secondary)', marginBottom: '0.2rem'}}>🌾 Carbohydrates</div>
                            <div style={{fontWeight: 'bold', color: '#4fc3f7'}}>{cCarb} / {dietPlan.daily_targets?.carbs || '?'}g</div>
                          </div>
                          <div style={{flex: 1, background: 'rgba(255,213,79,0.1)', border: '1px solid rgba(255,213,79,0.3)', borderRadius: '8px', padding: '0.6rem', textAlign: 'center'}}>
                            <div style={{fontSize: '0.8rem', color: 'var(--text-secondary)', marginBottom: '0.2rem'}}>🥑 Fat</div>
                            <div style={{fontWeight: 'bold', color: '#ffd54f'}}>{cFat} / {dietPlan.daily_targets?.fat || '?'}g</div>
                          </div>
                        </div>
                      </div>
                      <div className="meal" style={{border: 'none', padding: 0}}>
                        {day.meals && day.meals.length > 0 ? (
                          <ul className="meal-list" style={{listStyle: 'none', padding: 0, margin: 0, display: 'flex', flexDirection: 'column', gap: '1rem'}}>
                            {day.meals.map((meal, mealIdx) => {
                              const isChecked = checkedMeals[`${dayIdx}-${mealIdx}`];
                              return (
                                <li key={mealIdx} draggable className={isChecked ? 'meal-checked' : ''} onDragStart={() => handleDragStart(dayIdx, mealIdx)} onDragEnd={handleDragEnd} style={{background: isChecked ? 'rgba(129,199,132,0.05)' : 'rgba(0,0,0,0.2)', border: isChecked ? '1px solid rgba(129,199,132,0.3)' : '1px solid rgba(255,255,255,0.05)', padding: '1rem', borderRadius: '12px', transition: 'all 0.2s', cursor: 'grab'}}>
                                  <div className="meal-header" style={{display: 'flex', alignItems: 'center', gap: '10px', marginBottom: '0.5rem', fontSize: '1.1rem'}}>
                                    <span style={{cursor: 'grab', fontSize: '1rem', opacity: 0.4, userSelect: 'none'}} title="Dra for \u00e5 flytte">⠿</span>
                                    <span className="checkbox" onClick={() => toggleMeal(dayIdx, mealIdx)} style={{ cursor: 'pointer', fontSize: '1.3rem' }}>{isChecked ? '✅' : '⬜'}</span>
                                    <div style={{flex: 1, display: 'flex', alignItems: 'center', justifyContent: 'space-between'}}>
                                      <div onClick={() => toggleMeal(dayIdx, mealIdx)} style={{ cursor: 'pointer', display: 'flex', alignItems: 'center', gap: '8px' }}>
                                        {(meal.image || meal.video) && (
                                          <div style={{width: '32px', height: '32px', borderRadius: '6px', overflow: 'hidden', background: 'rgba(255,255,255,0.1)', display: 'flex', alignItems: 'center', justifyContent: 'center', flexShrink: 0}}>
                                            {meal.image ? (
                                              <a href={meal.image} target="_blank" rel="noopener noreferrer" style={{display: 'block', width: '100%', height: '100%'}} onClick={(e) => e.stopPropagation()}>
                                                <img src={meal.image} alt={meal.name} style={{width: '100%', height: '100%', objectFit: 'cover'}} title="Click to view image" />
                                              </a>
                                            ) : (
                                              <a href={meal.video} target="_blank" rel="noopener noreferrer" style={{textDecoration: 'none'}} onClick={(e) => e.stopPropagation()}>
                                                <span style={{fontSize: '1rem'}} title="Video available">🎥</span>
                                              </a>
                                            )}
                                          </div>
                                        )}
                                        <div>
                                          <strong style={{ color: 'var(--text-primary)' }}>{meal.type}:</strong> <span style={{color: 'var(--text-secondary)'}}>{meal.name}</span>
                                        </div>
                                      </div>
                                      <div className="meal-actions" style={{display: 'flex', gap: '8px'}}>
                                        <button onClick={() => copyMealToDay(dayIdx, mealIdx)} title="Copy to another day" style={{background: 'transparent', border: 'none', cursor: 'pointer', fontSize: '1rem', opacity: 0.6, transition: 'opacity 0.2s'}} onMouseOver={e => e.target.style.opacity = 1} onMouseOut={e => e.target.style.opacity = 0.6}>📋</button>
                                        <button onClick={() => editMeal(dayIdx, mealIdx)} title="Edit" style={{background: 'transparent', border: 'none', cursor: 'pointer', fontSize: '1rem', opacity: 0.6, transition: 'opacity 0.2s'}} onMouseOver={e => e.target.style.opacity = 1} onMouseOut={e => e.target.style.opacity = 0.6}>✏️</button>
                                        <button onClick={() => deleteMeal(dayIdx, mealIdx)} title="Delete" style={{background: 'transparent', border: 'none', cursor: 'pointer', fontSize: '1rem', opacity: 0.6, transition: 'opacity 0.2s'}} onMouseOver={e => e.target.style.opacity = 1} onMouseOut={e => e.target.style.opacity = 0.6}>🗑️</button>
                                      </div>
                                    </div>
                                  </div>
                                  {meal.macros && (
                                    <div className="macro-badges" style={{display: 'flex', gap: '0.5rem', marginLeft: '2.2rem', flexWrap: 'wrap'}}>
                                      <span className="badge badge-kcal" style={{background: 'rgba(255,140,105,0.1)', color: '#ff8c69', padding: '0.2rem 0.6rem', borderRadius: '4px', fontSize: '0.8rem'}}>{meal.macros.calories} kcal</span>
                                      <span className="badge badge-pro" style={{background: 'rgba(129,199,132,0.1)', color: '#81c784', padding: '0.2rem 0.6rem', borderRadius: '4px', fontSize: '0.8rem'}}>{meal.macros.protein}g P</span>
                                      <span className="badge badge-carb" style={{background: 'rgba(79,195,247,0.1)', color: '#4fc3f7', padding: '0.2rem 0.6rem', borderRadius: '4px', fontSize: '0.8rem'}}>{meal.macros.carbs}g C</span>
                                      <span className="badge badge-fat" style={{background: 'rgba(255,213,79,0.1)', color: '#ffd54f', padding: '0.2rem 0.6rem', borderRadius: '4px', fontSize: '0.8rem'}}>{meal.macros.fat}g F</span>
                                    </div>
                                  )}
                                  {(meal.ingredients || meal.recipe || meal.prep) && (
                                    <details className="meal-details" style={{marginLeft: '2.2rem', marginTop: '1rem'}}>
                                      <summary style={{cursor: 'pointer', color: 'var(--primary-color)', fontSize: '0.9rem', marginBottom: '0.5rem'}}>👨‍🍳 View Recipe & Ingredients</summary>
                                      <div className="meal-details-content" style={{padding: '1rem', background: 'rgba(0,0,0,0.2)', borderRadius: '8px', borderLeft: '3px solid var(--primary-color)', overflowX: 'auto'}}>
                                        {(meal.recipe || meal.prep) && <p style={{margin: '0 0 1rem 0', fontStyle: 'italic', color: 'var(--text-primary)'}}>{meal.recipe || meal.prep}</p>}
                                        {meal.ingredients && meal.ingredients.length > 0 && (
                                          <table className="ingredients-table" style={{width: '100%', fontSize: '0.85rem', color: 'var(--text-secondary)', borderCollapse: 'collapse'}}>
                                            <thead>
                                              <tr style={{borderBottom: '1px solid rgba(255,255,255,0.1)', textAlign: 'left'}}>
                                                <th style={{paddingBottom: '0.5rem'}}>Ingredient (Weight)</th><th style={{paddingBottom: '0.5rem'}}>Kcal</th><th style={{paddingBottom: '0.5rem'}}>P</th><th style={{paddingBottom: '0.5rem'}}>K</th><th style={{paddingBottom: '0.5rem'}}>F</th>
                                              </tr>
                                            </thead>
                                            <tbody>
                                              {meal.ingredients.map((ing, iIdx) => (
                                                <tr key={iIdx} style={{borderBottom: '1px solid rgba(255,255,255,0.05)'}}>
                                                  <td style={{padding: '0.5rem 0'}}><strong>{ing.name}</strong> ({ing.amount})</td>
                                                  <td>{ing.calories}</td><td>{ing.protein}g</td><td>{ing.carbs}g</td><td>{ing.fat}g</td>
                                                </tr>
                   ))}
                                            </tbody>
                                          </table>
                                        )}
                                      </div>
                                    </details>
                                  )}
                                </li>
                              )
                            })}
                          </ul>
                        ) : (<div className="content-text" style={{color: 'var(--text-secondary)'}}>No meals registered for this day.</div>)}

                        {(dietPlan.isCustom || editingMeal) && (
                          <div className="meal-edit-form" style={{marginTop: '1.5rem', padding: '1.5rem', background: editingMeal ? 'rgba(255, 213, 79, 0.05)' : 'rgba(79, 195, 247, 0.05)', borderRadius: '16px', border: editingMeal ? '1px dashed rgba(255, 213, 79, 0.3)' : '1px dashed rgba(79, 195, 247, 0.3)'}}>
                            <h4 style={{margin: '0 0 1.2rem 0', color: editingMeal ? '#ffd54f' : '#4fc3f7', fontSize: '1.2rem', display: 'flex', alignItems: 'center', gap: '0.6rem'}}>{editingMeal ? '✏️ Edit Meal' : `➕ Add Meal for ${day.name}`}</h4>
                            
                            {/* Toggle Metode */}
                            <div style={{display: 'flex', gap: '1rem', marginBottom: '1.5rem', background: 'rgba(0,0,0,0.2)', padding: '0.4rem', borderRadius: '12px', width: 'fit-content'}}>
                              <button onClick={() => setEntryMethod('ai')} style={{padding: '0.6rem 1.2rem', borderRadius: '8px', border: 'none', background: entryMethod === 'ai' ? 'var(--primary-color)' : 'transparent', color: 'white', cursor: 'pointer', fontSize: '0.9rem', fontWeight: '600'}}>🤖 AI Assistant</button>
                              <button onClick={() => setEntryMethod('manual')} style={{padding: '0.6rem 1.2rem', borderRadius: '8px', border: 'none', background: entryMethod === 'manual' ? '#81c784' : 'transparent', color: 'white', cursor: 'pointer', fontSize: '0.9rem', fontWeight: '600'}}>✍️ Manual Entry</button>
                            </div>

                            <div style={{display: 'flex', flexDirection: 'column', gap: '1rem'}}>
                              <div style={{display: 'flex', gap: '0.8rem', flexWrap: 'wrap'}}>
                                <select value={customMeal.type} onChange={e => setCustomMeal({...customMeal, type: e.target.value})} style={{flex: 1, minWidth: '120px', padding: '0.8rem', background: 'rgba(0,0,0,0.5)', color: 'white', border: '1px solid rgba(255,255,255,0.1)', borderRadius: '8px'}}>
                                  {availableTypes.map(type => (
                                    <option key={type} value={type}>{type}</option>
                   ))}
                                </select>
                                {entryMethod === 'manual' && (
                                  <input 
                                    type="text" 
                                    placeholder="What are you eating? (e.g. '200g chicken, 150g rice, broccoli')" 
                                    value={customMeal.name} 
                                    onChange={e => setCustomMeal({...customMeal, name: e.target.value})} 
                                    style={{flex: 3, minWidth: '200px', padding: '0.8rem', background: 'rgba(0,0,0,0.5)', color: 'white', border: '1px solid rgba(255,255,255,0.1)', borderRadius: '8px'}} 
                                  />
                                )}
                              </div>

                              {entryMethod === 'manual' && (
                                <div style={{display: 'grid', gridTemplateColumns: 'repeat(4, 1fr)', gap: '0.5rem', animation: 'fadeIn 0.3s ease-out'}}>
                                  <div className="form-group"><label style={{fontSize: '0.7rem', color: '#ff8c69'}}>Kcal</label><input type="number" placeholder="0" value={customMeal.calories} onChange={e => setCustomMeal({...customMeal, calories: e.target.value})} style={{padding: '0.6rem'}} /></div>
                                  <div className="form-group"><label style={{fontSize: '0.7rem', color: '#81c784'}}>Pro (g)</label><input type="number" placeholder="0" value={customMeal.protein} onChange={e => setCustomMeal({...customMeal, protein: e.target.value})} style={{padding: '0.6rem'}} /></div>
                                  <div className="form-group"><label style={{fontSize: '0.7rem', color: '#4fc3f7'}}>Carbs (g)</label><input type="number" placeholder="0" value={customMeal.carbs} onChange={e => setCustomMeal({...customMeal, carbs: e.target.value})} style={{padding: '0.6rem'}} /></div>
                                  <div className="form-group"><label style={{fontSize: '0.7rem', color: '#ffd54f'}}>Fat (g)</label><input type="number" placeholder="0" value={customMeal.fat} onChange={e => setCustomMeal({...customMeal, fat: e.target.value})} style={{padding: '0.6rem'}} /></div>
                                </div>
                              )}

                              <div style={{display: 'flex', gap: '0.8rem', marginTop: '0.5rem'}}>
                                {entryMethod === 'manual' ? (
                                  <>
                                    <button onClick={calculateCalories} disabled={isEstimating} className="generate-btn" style={{margin: 0, flex: 1, padding: '0.8rem', background: 'rgba(255,255,255,0.1)', border: '1px solid rgba(255,255,255,0.2)', fontSize: '0.9rem'}}>{isEstimating ? <span className="loader" style={{width: 16, height: 16}}></span> : '🧠 Estimate macros'}</button>
                                    <button onClick={() => addCustomMeal(dayIdx)} className="generate-btn" style={{margin: 0, flex: 2, padding: '0.8rem', background: 'linear-gradient(45deg, #81c784, #4caf50)', color: 'white', border: 'none', borderBottom: '2px solid #2e7d32'}}>{editingMeal ? 'Update meal' : 'Add meal'}</button>
                                    {editingMeal && <button onClick={() => { setEditingMeal(null); setCustomMeal({ type: 'Breakfast', name: '', calories: '', protein: '', carbs: '', fat: '' }); }} className="generate-btn" style={{margin: 0, padding: '0.8rem', background: 'rgba(255, 82, 82, 0.1)', border: '1px solid #ff5252', color: '#ff5252', fontSize: '0.9rem'}}>Cancel</button>}
                                  </>
                                ) : (
                                  <button onClick={() => generateMealSuggestions(dayIdx)} disabled={isMealLoading} className="generate-btn" style={{margin: 0, width: '100%', padding: '0.9rem', background: 'linear-gradient(45deg, #4fc3f7, #2196f3)', color: 'white', border: 'none'}}>
                                    {isMealLoading ? <span className="loader" style={{width: 20, height: 20}}></span> : '🤖 Generate suggestions'}
                                  </button>
                                )}
                              </div>

                              {aiMealSuggestions && aiMealSuggestions.list && (
                                <div style={{display: 'flex', flexDirection: 'column', gap: '1rem', marginTop: '1rem'}}>
                                  <h5 style={{margin: 0, color: 'white'}}>Choose a suggestion ({aiMealSuggestions.generatedType}):</h5>
                                  <div style={{display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(250px, 1fr))', gap: '1rem'}}>
                                    {aiMealSuggestions.list.map((sug, idx) => (
                                      <div key={idx} style={{background: 'rgba(0,0,0,0.3)', padding: '1rem', borderRadius: '12px', border: '1px solid rgba(79, 195, 247, 0.3)'}}>
                                        <h6 style={{margin: '0 0 0.5rem 0', color: '#4fc3f7', fontSize: '1rem'}}>{sug.name}</h6>
                                        <p style={{margin: '0 0 1rem 0', fontSize: '0.85rem', color: 'var(--text-secondary)'}}>
                                          {sug.macros.calories} kcal | P: {sug.macros.protein}g | C: {sug.macros.carbs}g | F: {sug.macros.fat}g
                                        </p>
                                        <button onClick={() => acceptSuggestion(sug, dayIdx)} style={{padding: '0.6rem', width: '100%', background: 'linear-gradient(45deg, #81c784, #4caf50)', color: 'white', border: 'none', borderRadius: '8px', cursor: 'pointer', fontWeight: 'bold'}}>
                                          Select this
                                        </button>
                                      </div>
                   ))}
                                  </div>
                                </div>
                              )}

                              {editingMeal && (
                                <button 
                                  onClick={() => {
                                    setEditingMeal(null);
                                    setAiMealSuggestions(null);
                                    setCustomMeal({ type: 'Breakfast', name: '', calories: '', protein: '', carbs: '', fat: '' });
                                  }}
                                  style={{background: 'rgba(255,255,255,0.1)', color: 'white', border: '1px solid rgba(255,255,255,0.2)', padding: '0.5rem', borderRadius: '8px', cursor: 'pointer', fontSize: '0.8rem'}}
                                >
                                  Cancel editing
                                </button>
                              )}
                            </div>
                          </div>
                        )}

                        <div style={{marginTop: '2rem', padding: '1.2rem', background: 'rgba(255, 140, 105, 0.05)', borderRadius: '12px', border: '1px dashed rgba(255, 140, 105, 0.3)'}}>
                          <h4 style={{margin: '0 0 0.5rem 0', color: '#ff8c69', fontSize: '1rem'}}>⚠️ Unplanned cheat meal today?</h4>
                          <p style={{fontSize: '0.85rem', color: 'var(--text-secondary)', marginBottom: '1rem'}}>Was the temptation too big for {day.name}? Enter exactly what you ate, and the Machine Brain will calibrate itself and delete future calories to get you back on track.</p>
                          <div style={{display: 'flex', gap: '0.5rem', alignItems: 'center'}}>
                            <input type="text" id={`cheat-${dayIdx}`} placeholder="E.g: A frozen pizza and a bag of chips..." style={{flex: 1, padding: '0.8rem', background: 'rgba(0,0,0,0.5)', color: 'white', border: '1px solid rgba(255,255,255,0.1)', borderRadius: '8px'}} />
                            <button onClick={() => {
                              const input = document.getElementById(`cheat-${dayIdx}`);
                              handleCompensate(input.value);
                              input.value = '';
                            }} className="generate-btn" style={{margin: 0, padding: '0.8rem 1.2rem', width: 'auto', background: 'rgba(255,140,105,0.1)', border: '1px solid #ff8c69', color: '#ff8c69'}}>
                              Fix the damage
                            </button>
                          </div>
                        </div>

                      </div>

                      {dayIdx === 6 && (
                        <div style={{marginTop: '2rem', padding: '1.5rem', background: 'rgba(224, 64, 251, 0.05)', borderRadius: '16px', border: '1px solid rgba(224, 64, 251, 0.3)', textAlign: 'center'}}>
                          <h4 style={{margin: '0 0 1rem 0', color: '#e040fb', fontSize: '1.2rem'}}>✨ The week is almost over!</h4>
                          <p style={{color: 'var(--text-secondary)', marginBottom: '1.5rem'}}>Ready to build diet plan for Week {currentWeek + 1}? Log your weight first, then we will generate a new plan.</p>
                          <button 
                            className="generate-btn" 
                            onClick={async () => {
                              if (!window.confirm(`Are you sure you want to generate a diet plan for Week ${currentWeek + 1}? The current plan will be saved to the archive.`)) return;
                              await savePlanToArchive(dietPlan, 'diet');
                              // Sett flag og naviger til Progress-fanen
                              setPendingNextWeek(true);
                              setActiveTab('progress');
                            }}
                            style={{
                              margin: 0,
                              background: 'linear-gradient(45deg, #e040fb, #7c4dff)',
                              border: 'none',
                              color: 'white',
                              padding: '1rem 2rem',
                              fontSize: '1.1rem',
                              fontWeight: 'bold',
                              borderRadius: '12px',
                              boxShadow: '0 4px 15px rgba(224, 64, 251, 0.3)'
                            }}
                          >
                            📊 Log Weight & Generate Week {currentWeek + 1}
                          </button>
                        </div>
                      )}
                    </div>
                    )
                  })()}
                </div>

                {/* ARKIV KNAPP FOR MAT */}
                <button className="generate-btn" onClick={() => savePlanToArchive(dietPlan, 'diet')} style={{marginTop: '2.5rem', background: 'rgba(129, 199, 132, 0.1)', border: '1px solid #81c784', color: '#81c784', fontSize: '1.1rem'}}>
                  🗄️ Save Diet Plan to Archive
                </button>
              </>
            )}
          </div>
          )
        )}

        {/* SIDE 3: TRENING (WORKOUT) */}
        {activeTab === 'workout' && (
          !(planStartDate || localStorage.getItem('fitpal_plan_start')) && !isWorkoutLoading && generationMode !== 'workout' ? <ProfileRequiredMessage /> : (
          <div className="glass-panel plan-container">
            {isWorkoutLoading && !workoutPlan ? (
               <div style={{textAlign: 'center', padding: '5rem'}}><span className="loader" style={{width: 50, height: 50}}></span><p style={{marginTop: '1rem'}}>Connecting to AI to build 7-day biomechanical matrix...</p></div>
            ) : !workoutPlan ? (
              <div style={{textAlign: 'center', margin: '3rem 0'}}>
                <h3 style={{fontSize: '1.5rem', marginBottom: '0.5rem'}}>🏋️ No Workout Plan Generated</h3>
                <p style={{color: 'var(--text-secondary)', marginBottom: '2rem', maxWidth: '500px', margin: '0 auto 2rem'}}>Your plan is automatically generated when you complete your profile. If you want a new plan, simply ask the AI in the Profile tab!</p>
              </div>
            ) : (
              <>
                {isWorkoutLoading && (
                  <div style={{display: 'flex', alignItems: 'center', gap: '0.8rem', background: 'rgba(79, 195, 247, 0.1)', padding: '0.8rem 1.2rem', borderRadius: '12px', border: '1px solid rgba(79, 195, 247, 0.3)', marginBottom: '1.5rem'}}>
                    <span className="loader" style={{width: 20, height: 20, borderWidth: '3px', borderColor: '#4fc3f7', borderBottomColor: 'transparent'}}></span>
                    <span style={{color: '#4fc3f7', fontWeight: 'bold'}}>AI is programming your workouts live...</span>
                  </div>
                )}
                <h2 className="section-title">🏋️ Your Custom Workout Program</h2>
                <p style={{marginBottom: "1rem", color: "var(--text-secondary)", lineHeight: "1.6"}}>{workoutPlan.explanation || `The AI has calculated exact volume requirements for your muscles based on the ${formData.split} split. The focus is tailored to your level (${formData.level.toLowerCase()}).`}</p>
                
                {workoutPlan.medical_considerations && workoutPlan.medical_considerations.length > 0 && (
                  <div style={{ padding: '1.5rem', background: 'rgba(79, 195, 247, 0.05)', borderLeft: '4px solid #4fc3f7', borderRadius: '0 12px 12px 0', marginBottom: '2rem' }}>
                    <h3 style={{ display: 'flex', alignItems: 'center', gap: '0.5rem', color: '#4fc3f7', marginBottom: '0.8rem', fontSize: '1.2rem' }}>
                      📋 Medisinske Hensyn Tatt Av AI (Dokumenter)
                    </h3>
                    <ul style={{ color: 'var(--text-secondary)', lineHeight: '1.6', paddingLeft: '1.5rem', margin: 0 }}>
                      {workoutPlan.medical_considerations.map((consideration, idx) => (
                        <li key={idx} style={{ marginBottom: '0.5rem' }}>{consideration}</li>
                      ))}
                    </ul>
                  </div>
                )}
                
                <div className="day-selector-container">
              {workoutPlan.days.map((day, i) => (
                <button 
                  key={i} 
                  onClick={() => setActiveDayIdx(i)}
                  className={`day-selector-btn ${i === activeDayIdx ? 'active' : ''}`}
                  style={{
                     padding: '0.8rem 1.4rem',
                     borderRadius: '12px',
                     border: 'none',
                     background: i === activeDayIdx ? 'linear-gradient(45deg, #4fc3f7, #2196f3)' : checkedWorkouts[i] ? 'rgba(76,175,80,0.15)' : 'rgba(255,255,255,0.05)',
                     color: i === activeDayIdx ? 'white' : checkedWorkouts[i] ? '#81c784' : 'var(--text-secondary)',
                     cursor: 'pointer',
                     fontWeight: i === activeDayIdx ? 'bold' : 'normal',
                     transition: 'all 0.2s',
                     fontSize: '1rem',
                     border: checkedWorkouts[i] && i !== activeDayIdx ? '1px solid rgba(76,175,80,0.3)' : 'none',
                  }}
                >
                  {day.name.substring(0, 3)} {checkedWorkouts[i] ? ' ✅' : (day.workout !== 'Rest day' && day.workout !== 'Hviledag') && ((day.exercises && day.exercises.length > 0) || (day.workout && day.workout.length > 0)) ? ' ✓' : ''}
                </button>
              ))}
            </div>

                <div style={{display: "flex", flexDirection: "column", gap: "1.5rem"}}>
                  {(() => {
                    const dayIdx = (workoutPlan.days && workoutPlan.days[activeDayIdx]) ? activeDayIdx : 0;
                    const day = workoutPlan.days ? workoutPlan.days[dayIdx] : null;
                    if (!day) return null;

                    return (
                    <div key={dayIdx} className="day-card" onDragOver={handleDragOver} onDrop={(e) => handleExerciseDrop(dayIdx, e)} onDragEnter={(e) => { e.preventDefault(); e.currentTarget.style.boxShadow = '0 0 20px rgba(79, 195, 247, 0.4)'; e.currentTarget.style.borderColor = 'rgba(79, 195, 247, 0.5)'; }} onDragLeave={(e) => { e.currentTarget.style.boxShadow = 'none'; e.currentTarget.style.borderColor = 'rgba(255,255,255,0.05)'; }} style={{background: 'rgba(255,255,255,0.02)', padding: '1.5rem', borderRadius: '16px', border: '1px solid rgba(255,255,255,0.05)', transition: 'box-shadow 0.2s, border-color 0.2s'}}>
                      <div className="day-header" style={{fontSize: '1.4rem', borderBottom: '1px solid rgba(255,255,255,0.1)', paddingBottom: '0.5rem', marginBottom: '1.5rem', display: 'flex', justifyContent: 'space-between', alignItems: 'center'}}>
                        <span>{day.name}</span>
                        <div style={{display: 'flex', gap: '0.5rem', alignItems: 'center'}}>
                          {day.workout && day.workout !== 'Rest day' && day.workout !== 'Hviledag' && (
                            <button
                              onClick={() => setCheckedWorkouts(prev => ({ ...prev, [dayIdx]: !prev[dayIdx] }))}
                              style={{
                                padding: '0.35rem 0.9rem', borderRadius: '20px', fontSize: '0.8rem', fontWeight: 'bold',
                                cursor: 'pointer', transition: 'all 0.3s',
                                background: checkedWorkouts[dayIdx] ? 'rgba(76,175,80,0.2)' : 'rgba(255,255,255,0.05)',
                                border: checkedWorkouts[dayIdx] ? '1px solid rgba(76,175,80,0.5)' : '1px solid rgba(255,255,255,0.15)',
                                color: checkedWorkouts[dayIdx] ? '#81c784' : 'var(--text-secondary)',
                              }}
                            >
                              {checkedWorkouts[dayIdx] ? '✅ Completed' : '☐ Mark as done'}
                            </button>
                          )}
                          {day.workout && (
                            <span style={{fontSize: '0.9rem', color: '#4fc3f7', background: 'rgba(79, 195, 247, 0.1)', padding: '0.3rem 0.8rem', borderRadius: '8px', border: '1px solid rgba(79, 195, 247, 0.3)'}}>
                              🎯 {day.workout}
                            </span>
                          )}
                        </div>
                      </div>
                      {/* Muskelgruppe-velger for dagen */}
                      {workoutPlan.isCustom && (
                        <div style={{marginBottom: '1.2rem', display: 'flex', gap: '0.8rem', alignItems: 'center', flexWrap: 'wrap'}}>
                          <label style={{fontSize: '0.85rem', color: 'var(--text-secondary)', whiteSpace: 'nowrap'}}>Today's Focus:</label>
                          <select 
                            value={day.workout || ''} 
                            onChange={e => {
                              const updatedPlan = JSON.parse(JSON.stringify(workoutPlan));
                              updatedPlan.days[dayIdx].workout = e.target.value;
                              setWorkoutPlan(updatedPlan);
                            }}
                            style={{flex: 1, minWidth: '180px', padding: '0.6rem', background: 'rgba(0,0,0,0.5)', color: 'white', border: '1px solid rgba(79, 195, 247, 0.3)', borderRadius: '8px', fontSize: '0.9rem'}}
                          >
                            <option value="">Select muscle group...</option>
                            {MUSCLE_GROUPS.map(mg => (
                              <option key={mg} value={mg}>{mg}</option>
                            ))}
                            <option value="Rest day">🛌 Rest Day</option>
                          </select>
                        </div>
                      )}
                      <div className="day-content">
                        <div className="workout" style={{border: 'none', padding: 0}}>
                          
                          {day.exercises && day.exercises.length > 0 ? (
                            <ul className="exercise-list" style={{listStyle: 'none', padding: 0, margin: 0, display: 'flex', flexDirection: 'column', gap: '0.8rem'}}>
                              {day.exercises.map((ex, i) => (
                                <li key={i} draggable onDragStart={() => handleExerciseDragStart(dayIdx, i)} onDragEnd={handleExerciseDragEnd} style={{display: 'flex', alignItems: 'center', gap: '0.8rem', padding: '1rem', background: 'rgba(0,0,0,0.2)', borderRadius: '8px', borderLeft: '3px solid var(--primary-color)', cursor: 'grab', transition: 'all 0.2s'}}>
                                  <span style={{cursor: 'grab', fontSize: '1rem', opacity: 0.4, userSelect: 'none'}} title="Dra for \u00e5 flytte">⠿</span>
                                  <div style={{flex: 1, display: 'flex', justifyContent: 'space-between', alignItems: 'center'}}>
                                    <div style={{display: 'flex', alignItems: 'center', gap: '0.8rem'}}>
                                      <strong style={{fontSize: '1.05rem', color: 'var(--text-primary)'}}>{ex.name}</strong>
                                    </div>
                                    <div style={{display: 'flex', alignItems: 'center', gap: '0.5rem'}}>
                                      <span style={{color: 'var(--text-secondary)', background: 'rgba(255,255,255,0.05)', padding: '0.2rem 0.6rem', borderRadius: '4px', fontSize: '0.9rem'}}>
                                        🔥 {ex.sets} sets × {ex.reps}
                                      </span>
                                      <div style={{display: 'flex', gap: '4px'}}>
                                        <button onClick={() => copyExerciseToDay(dayIdx, i)} title="Copy to another day" style={{background: 'transparent', border: 'none', cursor: 'pointer', fontSize: '1rem', opacity: 0.6, transition: 'opacity 0.2s'}} onMouseOver={e => e.target.style.opacity = 1} onMouseOut={e => e.target.style.opacity = 0.6}>📋</button>
                                        <button onClick={() => editExercise(dayIdx, i)} title="Edit" style={{background: 'transparent', border: 'none', cursor: 'pointer', fontSize: '1rem', opacity: 0.6, transition: 'opacity 0.2s'}} onMouseOver={e => e.target.style.opacity = 1} onMouseOut={e => e.target.style.opacity = 0.6}>✏️</button>
                                        <button onClick={() => deleteExercise(dayIdx, i)} title="Delete" style={{background: 'transparent', border: 'none', cursor: 'pointer', fontSize: '1rem', opacity: 0.6, transition: 'opacity 0.2s'}} onMouseOver={e => e.target.style.opacity = 1} onMouseOut={e => e.target.style.opacity = 0.6}>🗑️</button>
                                      </div>
                                    </div>
                                  </div>
                                </li>
                              ))}
                            </ul>
                          ) : (
                            <div style={{padding: '2rem', textAlign: 'center', background: 'rgba(0,0,0,0.2)', borderRadius: '8px'}}>
                              <p style={{color: "var(--text-secondary)", fontSize: '1.1rem'}}>{(day.workout === 'Rest day' || day.workout === 'Hviledag') ? '🛌 Rest day (Recovery)' : '💤 No exercises added yet'}</p>
                            </div>
                          )}

                          {/* LEGG TIL / REDIGER ØVELSE */}
                          <div className="exercise-edit-form" style={{marginTop: '1.5rem', padding: '1.5rem', background: editingExercise ? 'rgba(255, 213, 79, 0.05)' : 'rgba(79, 195, 247, 0.05)', borderRadius: '16px', border: editingExercise ? '1px dashed rgba(255, 213, 79, 0.3)' : '1px dashed rgba(79, 195, 247, 0.3)'}}>
                            <h4 style={{margin: '0 0 1rem 0', color: editingExercise ? '#ffd54f' : '#4fc3f7', fontSize: '1.1rem'}}>{editingExercise ? '✏️ Edit Exercise' : `➕ Add Exercise for ${day.name}`}</h4>
                            
                            {/* Toggle Metode */}
                            <div style={{display: 'flex', gap: '1rem', marginBottom: '1.5rem', background: 'rgba(0,0,0,0.2)', padding: '0.4rem', borderRadius: '12px', width: 'fit-content'}}>
                              <button onClick={() => setExerciseEntryMethod('ai')} style={{padding: '0.6rem 1.2rem', borderRadius: '8px', border: 'none', background: exerciseEntryMethod === 'ai' ? '#4fc3f7' : 'transparent', color: 'white', cursor: 'pointer', fontSize: '0.9rem', fontWeight: '600'}}>🤖 AI Suggestion</button>
                              <button onClick={() => setExerciseEntryMethod('manual')} style={{padding: '0.6rem 1.2rem', borderRadius: '8px', border: 'none', background: exerciseEntryMethod === 'manual' ? '#81c784' : 'transparent', color: 'white', cursor: 'pointer', fontSize: '0.9rem', fontWeight: '600'}}>✍️ Manual</button>
                            </div>

                            {exerciseEntryMethod === 'manual' ? (
                              <>
                                <div style={{display: 'flex', gap: '0.8rem', flexWrap: 'wrap', alignItems: 'flex-end'}}>
                                  <div className="form-group" style={{flex: 2, minWidth: '180px'}}>
                                    <label style={{fontSize: '0.8rem', color: 'var(--text-secondary)'}}>Exercise</label>
                                    <input type="text" placeholder="E.g: Bench Press, Squats..." value={customExercise.name} onChange={e => setCustomExercise({...customExercise, name: e.target.value})} style={{padding: '0.7rem'}} />
                                  </div>
                                  <div className="form-group" style={{flex: 0.5, minWidth: '80px'}}>
                                    <label style={{fontSize: '0.8rem', color: 'var(--text-secondary)'}}>Sets</label>
                                    <input type="number" placeholder="3" value={customExercise.sets} onChange={e => setCustomExercise({...customExercise, sets: e.target.value})} style={{padding: '0.7rem'}} />
                                  </div>
                                  <div className="form-group" style={{flex: 0.7, minWidth: '100px'}}>
                                    <label style={{fontSize: '0.8rem', color: 'var(--text-secondary)'}}>Reps</label>
                                    <input type="text" placeholder="8-12" value={customExercise.reps} onChange={e => setCustomExercise({...customExercise, reps: e.target.value})} style={{padding: '0.7rem'}} />
                                  </div>
                                </div>
                                <div style={{display: 'flex', gap: '0.8rem', marginTop: '1rem'}}>
                                  <button onClick={() => addCustomExercise(dayIdx)} className="generate-btn" style={{margin: 0, flex: 1, padding: '0.8rem', background: 'linear-gradient(45deg, #4fc3f7, #2196f3)', color: 'white', border: 'none'}}>{editingExercise ? 'Update exercise' : 'Add exercise'}</button>
                                  {editingExercise && <button onClick={() => { setEditingExercise(null); setCustomExercise({ name: '', sets: '', reps: '' }); }} className="generate-btn" style={{margin: 0, padding: '0.8rem', background: 'rgba(255, 82, 82, 0.1)', border: '1px solid #ff5252', color: '#ff5252'}}>Cancel</button>}
                                </div>
                              </>
                            ) : (
                              <>
                                <div style={{display: 'flex', gap: '0.8rem', flexWrap: 'wrap', alignItems: 'flex-end', marginBottom: '1rem'}}>
                                  <div className="form-group" style={{flex: 1, minWidth: '200px'}}>
                                    <label style={{fontSize: '0.8rem', color: 'var(--text-secondary)'}}>Muscle group for AI suggestions</label>
                                    <select value={selectedMuscleGroup} onChange={e => setSelectedMuscleGroup(e.target.value)} style={{padding: '0.7rem', background: 'rgba(0,0,0,0.5)', color: 'white', border: '1px solid rgba(79, 195, 247, 0.3)', borderRadius: '8px'}}>
                                      {MUSCLE_GROUPS.map(mg => (
                                        <option key={mg} value={mg}>{mg}</option>
                                      ))}
                                    </select>
                                  </div>
                                  <div className="form-group" style={{minWidth: '120px'}}>
                                    <label style={{fontSize: '0.8rem', color: 'var(--text-secondary)'}}>Level</label>
                                    <select value={formData.level} disabled style={{padding: '0.7rem', background: 'rgba(0,0,0,0.3)', color: 'var(--text-secondary)', border: '1px solid rgba(255,255,255,0.1)', borderRadius: '8px'}}>
                                      <option>{formData.level}</option>
                                    </select>
                                  </div>
                                </div>
                                <button onClick={() => generateExerciseSuggestions(dayIdx)} disabled={isExerciseLoading} className="generate-btn" style={{margin: 0, width: '100%', padding: '0.9rem', background: 'linear-gradient(45deg, #4fc3f7, #2196f3)', color: 'white', border: 'none'}}>
                                  {isExerciseLoading ? <span className="loader" style={{width: 20, height: 20}}></span> : `🤖 Generate 3 exercise suggestions for ${selectedMuscleGroup}`}
                                </button>

                                {aiExerciseSuggestions && aiExerciseSuggestions.list && (
                                  <div style={{display: 'flex', flexDirection: 'column', gap: '1rem', marginTop: '1rem'}}>
                                    <div style={{display: 'flex', justifyContent: 'space-between', alignItems: 'center'}}>
                                      <h5 style={{margin: 0, color: 'white'}}>Select exercises ({aiExerciseSuggestions.muscleGroup}):</h5>
                                      <button onClick={() => setAiExerciseSuggestions(null)} style={{background: 'rgba(255,255,255,0.1)', border: '1px solid rgba(255,255,255,0.2)', color: 'white', padding: '0.3rem 0.8rem', borderRadius: '8px', cursor: 'pointer', fontSize: '0.8rem'}}>Close suggestions</button>
                                    </div>
                                    <div style={{display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(220px, 1fr))', gap: '1rem'}}>
                                      {aiExerciseSuggestions.list.map((sug, idx) => {
                                        const isAdded = (aiExerciseSuggestions.added || []).includes(sug.name);
                                        return (
                                        <div key={idx} style={{background: isAdded ? 'rgba(129, 199, 132, 0.08)' : 'rgba(0,0,0,0.3)', padding: '1rem', borderRadius: '12px', border: isAdded ? '1px solid rgba(129, 199, 132, 0.5)' : '1px solid rgba(79, 195, 247, 0.3)', display: 'flex', flexDirection: 'column', gap: '0.8rem', transition: 'all 0.2s'}}>
                                          <h6 style={{margin: 0, color: isAdded ? '#81c784' : '#4fc3f7', fontSize: '1rem'}}>{isAdded ? '✅ ' : ''}{sug.name}</h6>
                                          <p style={{margin: 0, fontSize: '0.9rem', color: 'var(--text-secondary)'}}>
                                            {sug.sets} sets × {sug.reps}
                                          </p>
                                          <button onClick={() => acceptExerciseSuggestion(sug, dayIdx)} style={{padding: '0.6rem', width: '100%', background: isAdded ? 'rgba(129, 199, 132, 0.15)' : 'linear-gradient(45deg, #81c784, #4caf50)', color: isAdded ? '#81c784' : 'white', border: isAdded ? '1px solid rgba(129, 199, 132, 0.3)' : 'none', borderRadius: '8px', cursor: 'pointer', fontWeight: 'bold', marginTop: 'auto'}}>
                                            {isAdded ? 'Add again' : 'Add'}
                                          </button>
                                        </div>
                                        );
                                      })}
                                    </div>
                                  </div>
                                )}

                                {editingExercise && (
                                  <button 
                                    onClick={() => {
                                      setEditingExercise(null);
                                      setAiExerciseSuggestions(null);
                                      setCustomExercise({ name: '', sets: '', reps: '' });
                                    }}
                                    style={{marginTop: '1rem', background: 'rgba(255,255,255,0.1)', color: 'white', border: '1px solid rgba(255,255,255,0.2)', padding: '0.5rem', borderRadius: '8px', cursor: 'pointer', fontSize: '0.8rem', width: '100%'}}
                                  >
                                    Cancel editing
                                  </button>
                                )}
                              </>
                            )}
                          </div>
                        </div>
                      </div>

                      {dayIdx === 6 && (
                        <div style={{marginTop: '2rem', padding: '1.5rem', background: 'rgba(224, 64, 251, 0.05)', borderRadius: '16px', border: '1px solid rgba(224, 64, 251, 0.3)', textAlign: 'center'}}>
                          <h4 style={{margin: '0 0 1rem 0', color: '#e040fb', fontSize: '1.2rem'}}>✨ The week is almost over!</h4>
                          <p style={{color: 'var(--text-secondary)', marginBottom: '1.5rem'}}>Ready to build the workout plan for Week {currentWeek + 1}? Your current plan will be saved to the archive, and AI will generate fresh exercises for next week.</p>
                          <button 
                            className="generate-btn" 
                            onClick={async () => {
                              if (!window.confirm(`Are you sure you want to generate a workout plan for Week ${currentWeek + 1}? The current plan will be saved to the archive.`)) return;
                              await savePlanToArchive(workoutPlan, 'workout');
                              openWorkoutChat();
                            }}
                            style={{
                              margin: 0,
                              background: 'linear-gradient(45deg, #e040fb, #7c4dff)',
                              border: 'none',
                              color: 'white',
                              padding: '1rem 2rem',
                              fontSize: '1.1rem',
                              fontWeight: 'bold',
                              borderRadius: '12px',
                              boxShadow: '0 4px 15px rgba(224, 64, 251, 0.3)'
                            }}
                          >
                            🏋️ Generate Workout Plan for Week {currentWeek + 1}
                          </button>
                        </div>
                      )}
                    </div>
                    )
                  })()}
                </div>

                {/* ARKIV KNAPP FOR TRENING */}
                <button className="generate-btn" onClick={() => savePlanToArchive(workoutPlan, 'workout')} style={{marginTop: '2.5rem', background: 'rgba(79, 195, 247, 0.1)', border: '1px solid #4fc3f7', color: '#4fc3f7', fontSize: '1.1rem'}}>
                  🗄️ Save Workout Plan to Archive
                </button>
              </>
            )}
          </div>
          )
        )}

        {/* SIDE 4: HANDLELISTE */}
        {activeTab === 'shopping' && (
          !(planStartDate || localStorage.getItem('fitpal_plan_start') || dietPlan) ? <ProfileRequiredMessage /> : (
          <div className="glass-panel plan-container">
            {isShoppingLoading ? (
               <div style={{textAlign: 'center', padding: '5rem'}}><span className="loader" style={{width: 50, height: 50}}></span><p style={{marginTop: '1rem'}}>AI is summarizing groceries for all 7 days, aggregating quantities and sorting them into store categories...</p></div>
            ) : !shoppingList ? (
              dietPlan ? (
                <div style={{textAlign: 'center', margin: '3rem 0'}}>
                  <h3>🛒 Your diet plan has been updated!</h3>
                  <p style={{color: 'var(--text-secondary)', marginBottom: '1.5rem'}}>Click below to regenerate the shopping list based on your current meals.</p>
                  <button className="generate-btn" onClick={() => fetchShoppingList()} style={{margin: '0 auto', maxWidth: '350px'}}>🔄 Generate Shopping List</button>
                </div>
              ) : (
              <div style={{textAlign: 'center', margin: '3rem 0'}}>
                <h3>You must create a DIET plan first!</h3>
                <p style={{color: 'var(--text-secondary)', marginBottom: '1.5rem'}}>Generate a diet plan, then come back here for your shopping list.</p>
                <button className="generate-btn" onClick={() => setActiveTab('profile')} style={{margin: '0 auto', maxWidth: '300px'}}>Go to Profile</button>
              </div>
              )
            ) : (
              <>
                {/* Header with counter */}
                <div style={{display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '1.5rem', flexWrap: 'wrap', gap: '1rem'}}>
                  <div>
                    <h2 className="section-title" style={{marginBottom: '0.3rem'}}>🛒 Your AI Shopping List for the Week</h2>
                    <p style={{color: 'var(--text-secondary)', fontSize: '0.9rem', margin: 0}}>
                      Aggregated for the entire week — tap items you already have
                    </p>
                  </div>
                  <div style={{
                    background: shoppingList.flatMap(c => c.items).filter(i => !checkedShoppingItems[i]).length === 0 ? 'rgba(129,199,132,0.15)' : 'rgba(79,195,247,0.15)',
                    border: `1px solid ${shoppingList.flatMap(c => c.items).filter(i => !checkedShoppingItems[i]).length === 0 ? 'rgba(129,199,132,0.4)' : 'rgba(79,195,247,0.3)'}`,
                    borderRadius: '14px', padding: '0.6rem 1.2rem', textAlign: 'center', minWidth: '80px'
                  }}>
                    <div style={{fontSize: '1.6rem', fontWeight: 'bold', color: shoppingList.flatMap(c => c.items).filter(i => !checkedShoppingItems[i]).length === 0 ? '#81c784' : '#4fc3f7'}}>
                      {shoppingList.flatMap(c => c.items).filter(i => !checkedShoppingItems[i]).length}
                    </div>
                    <div style={{fontSize: '0.75rem', color: 'var(--text-secondary)'}}>to buy</div>
                  </div>
                  <button
                    onClick={() => { localStorage.removeItem('fitpal_shopping_list'); setShoppingList(null); fetchShoppingList(); }}
                    disabled={isShoppingLoading}
                    style={{
                      background: 'rgba(79,195,247,0.15)', border: '1px solid rgba(79,195,247,0.3)',
                      color: '#4fc3f7', borderRadius: '14px', padding: '0.6rem 1.2rem',
                      cursor: isShoppingLoading ? 'default' : 'pointer', fontWeight: 'bold'
                    }}>
                    🔄 Regenerate
                  </button>
                </div>

                {/* Grid cards — only showing unchecked items, hiding empty categories */}
                {shoppingList.flatMap(c => c.items).filter(i => !checkedShoppingItems[i]).length === 0 ? (
                  <div style={{textAlign: 'center', padding: '2.5rem 1rem', background: 'rgba(129,199,132,0.05)', borderRadius: '16px', border: '1px solid rgba(129,199,132,0.2)', marginBottom: '1.5rem'}}>
                    <span style={{fontSize: '3rem'}}>✅</span>
                    <p style={{color: '#81c784', fontWeight: 'bold', fontSize: '1.2rem', margin: '0.5rem 0'}}>All done!</p>
                    <p style={{color: 'var(--text-secondary)', margin: 0}}>You have everything you need for this week</p>
                  </div>
                ) : (
                  <div className="shopping-grid" style={{display: 'grid', gridTemplateColumns: 'repeat(auto-fill, minmax(280px, 1fr))', gap: '1.5rem', marginBottom: '1.5rem'}}>
                    {shoppingList
                      .map(cat => ({...cat, items: cat.items.filter(item => !checkedShoppingItems[item])}))
                      .filter(cat => cat.items.length > 0)
                      .map((category, idx) => (
                        <div key={idx} style={{background: 'rgba(255,255,255,0.02)', border: '1px solid rgba(255,255,255,0.05)', borderRadius: '12px', padding: '1.2rem', height: 'fit-content'}}>
                          <h3 style={{color: 'var(--primary-color)', marginBottom: '1rem', borderBottom: '1px solid rgba(255,255,255,0.1)', paddingBottom: '0.5rem'}}>{category.name}</h3>
                          <ul style={{listStyle: 'none', padding: 0, margin: 0, display: 'flex', flexDirection: 'column', gap: '0.6rem'}}>
                            {category.items.map((item, itemIdx) => (
                              <li key={itemIdx} onClick={() => toggleShoppingItem(item)} style={{display: 'flex', alignItems: 'center', gap: '0.8rem', fontSize: '1.05rem', color: 'var(--text-primary)', cursor: 'pointer', padding: '0.5rem', borderRadius: '8px', transition: 'all 0.2s'}}
                              onMouseEnter={e => e.currentTarget.style.background = 'rgba(255,255,255,0.05)'}
                              onMouseLeave={e => e.currentTarget.style.background = 'transparent'}
                              >
                                <span style={{fontSize: '1.3rem'}}>⬜</span> {item}
                              </li>
                            ))}
                          </ul>
                        </div>
                    ))}
                  </div>
                )}

                {/* Already have — collapsible */}
                {shoppingList.flatMap(c => c.items).filter(i => checkedShoppingItems[i]).length > 0 && (
                  <div style={{marginTop: '0.5rem'}}>
                    <div onClick={() => setShowOwnedItems(!showOwnedItems)} style={{
                      display: 'flex', alignItems: 'center', gap: '0.6rem', cursor: 'pointer',
                      padding: '0.8rem', borderRadius: '10px', background: 'rgba(255,255,255,0.02)',
                      border: '1px solid rgba(255,255,255,0.06)'
                    }}>
                      <span style={{color: 'var(--text-secondary)', fontSize: '0.9rem', transition: 'transform 0.2s', transform: showOwnedItems ? 'rotate(90deg)' : 'none', display: 'inline-block'}}>▶</span>
                      <span style={{color: 'var(--text-secondary)', fontSize: '0.9rem'}}>
                        ✅ Already have ({shoppingList.flatMap(c => c.items).filter(i => checkedShoppingItems[i]).length} items)
                      </span>
                    </div>
                    {showOwnedItems && (
                      <div style={{padding: '0.8rem 0 0 0'}}>
                        <button onClick={() => setCheckedShoppingItems({})} style={{
                          padding: '0.4rem 0.8rem', borderRadius: '8px', marginBottom: '0.8rem',
                          border: '1px solid rgba(255,255,255,0.1)', background: 'transparent',
                          color: 'var(--text-secondary)', cursor: 'pointer', fontSize: '0.8rem'
                        }}>↩️ Move all back to list</button>
                        <div className="shopping-grid" style={{display: 'grid', gridTemplateColumns: 'repeat(auto-fill, minmax(280px, 1fr))', gap: '1rem'}}>
                          {shoppingList
                            .map(cat => ({...cat, items: cat.items.filter(item => checkedShoppingItems[item])}))
                            .filter(cat => cat.items.length > 0)
                            .map((category, idx) => (
                              <div key={`owned-${idx}`} style={{background: 'rgba(129,199,132,0.03)', border: '1px solid rgba(129,199,132,0.1)', borderRadius: '12px', padding: '1rem', height: 'fit-content'}}>
                                <h3 style={{color: 'rgba(129,199,132,0.6)', marginBottom: '0.8rem', borderBottom: '1px solid rgba(129,199,132,0.1)', paddingBottom: '0.4rem', fontSize: '0.9rem'}}>{category.name}</h3>
                                <ul style={{listStyle: 'none', padding: 0, margin: 0, display: 'flex', flexDirection: 'column', gap: '0.4rem'}}>
                                  {category.items.map((item, itemIdx) => (
                                    <li key={itemIdx} onClick={() => toggleShoppingItem(item)} style={{display: 'flex', alignItems: 'center', gap: '0.8rem', fontSize: '0.9rem', color: 'rgba(255,255,255,0.3)', cursor: 'pointer', textDecoration: 'line-through', padding: '0.3rem', borderRadius: '6px', transition: 'all 0.2s'}}>
                                      <span style={{fontSize: '1.1rem'}}>✅</span> {item}
                                    </li>
                                  ))}
                                </ul>
                              </div>
                          ))}
                        </div>
                      </div>
                    )}
                  </div>
                )}
              </>
            )}
          </div>
          )
        )}

        {/* SIDE 5: FREMDRIFT */}
        {activeTab === 'progress' && (
          !(planStartDate || localStorage.getItem('fitpal_plan_start')) ? <ProfileRequiredMessage /> :
          <ProgressDashboard 
            key={refreshProgress} 
            pendingNextWeek={pendingNextWeek}
            currentWeek={currentWeek}
            onWeightLoggedAndContinue={() => {
              setPendingNextWeek(false);
              openMealChat(true);
            }}
          />
        )}

                   {/* SIDE 6: ARKIV */}
        {activeTab === 'archive' && (
          (() => {
          const dietPlans = savedPlans.filter(p => p.plan_type === 'diet');
          const workoutPlans = savedPlans.filter(p => p.plan_type === 'workout');
          const fmtWkDate = (iso) => { if (!iso) return ''; const d = new Date(iso + 'T12:00:00'); return d.toLocaleDateString('en-US', { day: 'numeric', month: 'short' }); };

          const renderPlanCard = (plan) => (
            <div key={plan.id} style={{background: 'rgba(255,255,255,0.02)', padding: '1.5rem', borderRadius: '16px', border: `1px solid ${plan.plan_type === 'diet' ? 'rgba(129, 199, 132, 0.3)' : 'rgba(79, 195, 247, 0.3)'}`, display: 'flex', flexDirection: 'column', gap: '1rem', cursor: 'pointer', transition: 'transform 0.2s'}} onClick={() => setPreviewPlan(plan)} onMouseEnter={e => e.currentTarget.style.transform = 'translateY(-3px)'} onMouseLeave={e => e.currentTarget.style.transform = 'none'}>
              <div style={{display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start'}}>
                <span style={{color: 'var(--text-secondary)', fontSize: '0.85rem'}}>{new Date(plan.created_at).toLocaleDateString('en-US')}</span>
              </div>
              {plan.week_number && (
                <div style={{display: 'flex', alignItems: 'center', gap: '0.6rem', flexWrap: 'wrap'}}>
                  <span style={{background: 'rgba(255, 213, 79, 0.15)', color: '#ffd54f', padding: '0.25rem 0.7rem', borderRadius: '6px', fontSize: '0.8rem', fontWeight: 'bold', border: '1px solid rgba(255, 213, 79, 0.3)'}}>
                    📅 Week {plan.week_number}
                  </span>
                  {plan.week_start_date && plan.week_end_date && (
                    <span style={{color: 'var(--text-secondary)', fontSize: '0.8rem'}}>
                      {fmtWkDate(plan.week_start_date)} – {fmtWkDate(plan.week_end_date)}
                    </span>
                  )}
                </div>
              )}
              <h3 style={{margin: 0, fontSize: '1.1rem', color: 'var(--text-primary)'}}>{plan.title}</h3>
              <div style={{marginTop: 'auto', display: 'flex', justifyContent: 'space-between', alignItems: 'center'}}>
                <span style={{color: 'var(--text-secondary)', fontSize: '0.85rem'}}>Click to read</span>
                <button className="generate-btn" onClick={(e) => deleteFromArchive(plan.id, e)} style={{width: 'auto', margin: 0, padding: '0.4rem 0.8rem', background: 'rgba(255, 82, 82, 0.1)', border: '1px solid #ff5252', color: '#ff5252', fontSize: '0.8rem'}}>Delete</button>
              </div>
            </div>
          );

          return (
          <div className="glass-panel plan-container">
             <h2 className="section-title" style={{color: '#ffd54f'}}>🗄️ Your Personal Archive</h2>
             <p style={{marginBottom: "2rem", color: "var(--text-secondary)"}}>The history of your previously generated meal and workout plans.</p>

             {savedPlans.length === 0 ? (
                <div style={{textAlign: 'center', margin: '3rem 0'}}>
                   <h3>The archive is empty!</h3>
                   <p style={{color: 'var(--text-secondary)'}}>Go back to the Diet or Workout tab and click the save button to add something here.</p>
                </div>
             ) : (
               <div style={{display: 'flex', flexDirection: 'column', gap: '3rem'}}>

                 {/* MATPLANER */}
                 <div>
                   <div onClick={() => setArchiveOpen(prev => ({...prev, diet: !prev.diet}))} style={{display: 'flex', alignItems: 'center', gap: '0.8rem', marginBottom: archiveOpen.diet ? '1.2rem' : '0', paddingBottom: '0.8rem', borderBottom: '2px solid rgba(129, 199, 132, 0.3)', cursor: 'pointer', userSelect: 'none', transition: 'margin 0.3s ease'}}>
                     <span style={{fontSize: '1.5rem'}}>🍏</span>
                     <h3 style={{margin: 0, fontSize: '1.3rem', color: '#81c784'}}>Diet Plans</h3>
                     <span style={{background: 'rgba(129, 199, 132, 0.15)', color: '#81c784', padding: '0.2rem 0.6rem', borderRadius: '12px', fontSize: '0.8rem', fontWeight: 'bold'}}>{dietPlans.length}</span>
                     <span style={{marginLeft: 'auto', color: '#81c784', fontSize: '1.2rem', transition: 'transform 0.3s ease', transform: archiveOpen.diet ? 'rotate(180deg)' : 'rotate(0deg)'}}>▼</span>
                   </div>
                   {archiveOpen.diet && (
                     dietPlans.length === 0 ? (
                       <p style={{color: 'var(--text-secondary)', fontStyle: 'italic', padding: '1rem 0'}}>No diet plans saved yet.</p>
                     ) : (
                       <div style={{display: 'grid', gridTemplateColumns: 'repeat(auto-fill, minmax(280px, 1fr))', gap: '1.2rem', animation: 'fadeIn 0.3s ease-out'}}>
                         {dietPlans.map(renderPlanCard)}
                       </div>
                     )
                   )}
                 </div>

                 {/* TRENINGSPLANER */}
                 <div>
                   <div onClick={() => setArchiveOpen(prev => ({...prev, workout: !prev.workout}))} style={{display: 'flex', alignItems: 'center', gap: '0.8rem', marginBottom: archiveOpen.workout ? '1.2rem' : '0', paddingBottom: '0.8rem', borderBottom: '2px solid rgba(79, 195, 247, 0.3)', cursor: 'pointer', userSelect: 'none', transition: 'margin 0.3s ease'}}>
                     <span style={{fontSize: '1.5rem'}}>🏋️</span>
                     <h3 style={{margin: 0, fontSize: '1.3rem', color: '#4fc3f7'}}>Workout Plans</h3>
                     <span style={{background: 'rgba(79, 195, 247, 0.15)', color: '#4fc3f7', padding: '0.2rem 0.6rem', borderRadius: '12px', fontSize: '0.8rem', fontWeight: 'bold'}}>{workoutPlans.length}</span>
                     <span style={{marginLeft: 'auto', color: '#4fc3f7', fontSize: '1.2rem', transition: 'transform 0.3s ease', transform: archiveOpen.workout ? 'rotate(180deg)' : 'rotate(0deg)'}}>▼</span>
                   </div>
                   {archiveOpen.workout && (
                     workoutPlans.length === 0 ? (
                       <p style={{color: 'var(--text-secondary)', fontStyle: 'italic', padding: '1rem 0'}}>No workout plans saved yet.</p>
                     ) : (
                       <div style={{display: 'grid', gridTemplateColumns: 'repeat(auto-fill, minmax(280px, 1fr))', gap: '1.2rem', animation: 'fadeIn 0.3s ease-out'}}>
                         {workoutPlans.map(renderPlanCard)}
                       </div>
                     )
                   )}
                 </div>

               </div>
             )}
          </div>
          );
        })()
      )}
      </div>
      
      <Chatbot 
        currentPlan={activeTab === 'workout' ? workoutPlan : dietPlan} 
        planType={activeTab}
        onPlanUpdate={(newPlan) => activeTab === 'workout' ? setWorkoutPlan(newPlan) : handlePlanUpdate(newPlan)}
        generationMode={generationMode}
        profile={formData}
        onPrefsReady={onPrefsReady}
        userName={userName}
        currentWeek={currentWeek}
        planActive={planActive}
        dietPlan={dietPlan}
        workoutPlan={workoutPlan}
        onCheckMeals={(dayIdx) => {
          const meals = dietPlan?.days?.[dayIdx]?.meals || [];
          const newChecks = { ...checkedMeals };
          meals.forEach((_, mealIdx) => { newChecks[`${dayIdx}-${mealIdx}`] = true; });
          setCheckedMeals(newChecks);
        }}
        onCheckSpecificMeals={(dayIdx, mealIndices) => {
          const newChecks = { ...checkedMeals };
          // First: clear ALL meals for this day
          const allMeals = dietPlan?.days?.[dayIdx]?.meals || [];
          allMeals.forEach((_, mealIdx) => { delete newChecks[`${dayIdx}-${mealIdx}`]; });
          // Then: only check the ones the user ate
          mealIndices.forEach(mealIdx => { newChecks[`${dayIdx}-${mealIdx}`] = true; });
          setCheckedMeals(newChecks);
        }}
        onCheckWorkout={(dayIdx) => {
          setCheckedWorkouts(prev => ({ ...prev, [dayIdx]: true }));
        }}
      />
    </div>
  );
}

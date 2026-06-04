import { useState, useRef, useEffect } from 'react';

export default function Chatbot({ 
  currentPlan, 
  planType, 
  onPlanUpdate, 
  generationMode, // 'none', 'diet', 'workout'
  profile, // same as mealPlanProfile
  onPrefsReady, // replacing onMealPlanReady
  userName,
  currentWeek,
  // Daily check-in props
  planActive,
  dietPlan,
  workoutPlan,
  onCheckMeals,      // (dayIdx) => void — auto-check all meals for a day
  onCheckSpecificMeals, // (dayIdx, mealIndices[]) => void — check specific meals
  onCheckWorkout,    // (dayIdx) => void — mark workout day as done
}) {
  const [isOpen, setIsOpen] = useState(false);
  const [messages, setMessages] = useState([
    { role: 'assistant', content: 'Hi! I am FitPal Assist 🤖 Do you have any questions about the weekly plan, or would you like me to replace something for you?' }
  ]);
  const [input, setInput] = useState('');
  const [loading, setLoading] = useState(false);
  const [activeGenMode, setActiveGenMode] = useState('none');
  const [preferences, setPreferences] = useState('');
  const [checkinMode, setCheckinMode] = useState(false);
  const messagesEndRef = useRef(null);
  const fileInputRef = useRef(null);

  // Helper: get today's day index (0=Monday)
  const getCurrentDayIndex = () => {
    const jsDay = new Date().getDay(); // 0=Sun
    return jsDay === 0 ? 6 : jsDay - 1; // 0=Mon
  };

  const getTodayDayName = () => {
    const names = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday'];
    return names[getCurrentDayIndex()];
  };

  const isTodayTrainingDay = () => {
    if (!workoutPlan?.days) return false;
    const todayIdx = getCurrentDayIndex();
    const day = workoutPlan.days[todayIdx];
    return day && day.workout !== 'Rest day' && day.workout !== 'Hviledag' && day.exercises?.length > 0;
  };

  // Daily check-in: auto-open chatbot once per day
  useEffect(() => {
    if (!planActive || !dietPlan) return;
    const today = new Date().toDateString();
    const lastCheckin = localStorage.getItem('fitpal_last_checkin');
    if (lastCheckin === today) return; // Already checked in today

    // Wait 1 second after app load, then open
    const timer = setTimeout(() => {
      const dayName = getTodayDayName();
      const isGymDay = isTodayTrainingDay();
      const gymInfo = isGymDay ? workoutPlan.days[getCurrentDayIndex()] : null;

      let checkinMsg = `Hey ${userName || 'there'}! 👋 Quick daily check-in for ${dayName}:\n\n`;
      checkinMsg += `🍽️ Did you eat all your meals today?\n`;
      if (isGymDay) {
        checkinMsg += `🏋️ Today is **${gymInfo?.workout}** day — did you train?`;
      } else {
        checkinMsg += `😌 Today is a rest day — enjoy your recovery!`;
      }

      setMessages([{ role: 'assistant', content: checkinMsg }]);
      setCheckinMode(true);
      setIsOpen(true);
    }, 1500);

    return () => clearTimeout(timer);
  }, [planActive, dietPlan]);

  const scrollToBottom = () => {
    messagesEndRef.current?.scrollIntoView({ behavior: "smooth" });
  };

  useEffect(() => {
    scrollToBottom();
  }, [messages]);

  // Når generationMode aktiveres: Åpne chatbot og start for-generering chat
  useEffect(() => {
    if (generationMode === 'diet' || generationMode === 'workout') {
      setActiveGenMode(generationMode);
      setIsOpen(true);
      setPreferences('');
      setMessages([{ role: 'assistant', content: '⏳ Connecting to FitPal AI...' }]);
      setLoading(true);

      const startChat = async () => {
        try {
          const endpoint = generationMode === 'diet' ? '/api/mealplan/chat' : '/api/workout/chat';
          const token = localStorage.getItem('token');
          const res = await fetch(`http://localhost:8000${endpoint}`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json', 'Authorization': `Bearer ${token}` },
            body: JSON.stringify({ messages: [], profile: profile || {}, current_week: currentWeek || 1 })
          });
          if (res.ok) {
            const data = await res.json();
            setMessages([{ role: 'assistant', content: data.response }]);
          } else {
            setMessages([{ role: 'assistant', content: `Hi ${userName || 'there'}! 👋 I am ready to create your plan. Any specific preferences?` }]);
          }
        } catch (e) {
          setMessages([{ role: 'assistant', content: `Hi ${userName || 'there'}! 👋 Any preferences before we generate?` }]);
        } finally {
          setLoading(false);
        }
      };
      startChat();
    }
  }, [generationMode]);

  const handleFileUpload = async (e) => {
    const file = e.target.files[0];
    if (!file) return;

    const tempMessage = { role: 'user', content: `📎 Uploaded document: ${file.name}\n\n*Analyzing...*` };
    const newMessages = [...messages, tempMessage];
    setMessages(newMessages);
    setLoading(true);

    try {
      const token = localStorage.getItem('token');
      const formData = new FormData();
      formData.append('file', file);
      formData.append('doc_type', 'annet');

      const response = await fetch('http://localhost:8000/api/documents/upload', {
        method: 'POST',
        headers: { 'Authorization': `Bearer ${token}` },
        body: formData
      });

      if (response.ok) {
        const data = await response.json();
        const summary = data.summary;
        
        const finalMessage = { 
          role: 'user', 
          content: `📎 Document uploaded: ${file.name}\n\n[System: Document summary extracted: "${summary}". Please update my current plan (if necessary) to respect these clinical constraints.]` 
        };
        
        const messagesWithFile = [...messages, finalMessage];
        setMessages(messagesWithFile);
        
        // Auto-trigger chat logic if we are in active plan mode
        if (activeGenMode === 'none' && currentPlan) {
            await doChatRequest(messagesWithFile);
        } else {
            setLoading(false);
        }
      } else {
        setMessages([...messages, { role: 'user', content: `📎 Failed to upload ${file.name}` }]);
        setLoading(false);
      }
    } catch (err) {
      setMessages([...messages, { role: 'user', content: `📎 Network error uploading ${file.name}` }]);
      setLoading(false);
    }
    
    // Reset file input
    if (fileInputRef.current) fileInputRef.current.value = '';
  };

  const doChatRequest = async (currentMsgs) => {
    try {
      const token = localStorage.getItem('token');
      const response = await fetch('http://localhost:8000/api/chat', {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          'Authorization': `Bearer ${token}`
        },
        body: JSON.stringify({
          messages: currentMsgs.map(m => ({role: m.role, content: m.content})),
          current_plan: currentPlan,
          plan_type: planType
        })
      });

      if (response.ok) {
        const data = await response.json();
        
        let responseMessages = [...currentMsgs, { role: data.role, content: data.content }];
        
        if (data.updated_plan) {
            onPlanUpdate(data.updated_plan);
            responseMessages.push({ role: 'assistant', content: '✅ I just published the new changes to your weekly plan and shopping list in the background!' });
        }
        
        setMessages(responseMessages);
      } else {
        setMessages([...currentMsgs, { role: 'assistant', content: 'Sorry, the server responded with an error.' }]);
      }
    } catch (err) {
      setMessages([...currentMsgs, { role: 'assistant', content: 'Lost connection to the FitPal brain.' }]);
    } finally {
      setLoading(false);
    }
  };

  const sendMessage = async (e) => {
    e.preventDefault();
    if (!input.trim()) return;

    const userMessage = { role: 'user', content: input };
    const newMessages = [...messages, userMessage];
    setMessages(newMessages);
    const userText = input;
    setInput('');

    // Intercept: if we're waiting for skipped meals, handle locally
    if (checkinMode && checkinStep === 'awaiting_skipped') {
      handleSkippedResponse(userText);
      return;
    }

    setLoading(true);

    if (activeGenMode !== 'none') {
      try {
        const endpoint = activeGenMode === 'diet' ? '/api/mealplan/chat' : '/api/workout/chat';
        const token = localStorage.getItem('token');
        const res = await fetch(`http://localhost:8000${endpoint}`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json', 'Authorization': `Bearer ${token}` },
          body: JSON.stringify({ messages: newMessages, profile: profile || {}, current_week: currentWeek || 1 })
        });
        if (res.ok) {
          const data = await res.json();
          setMessages([...newMessages, { role: 'assistant', content: data.response }]);
          if (data.is_ready && data.preferences_summary) {
            setPreferences(data.preferences_summary);
            setTimeout(() => {
              if (onPrefsReady) onPrefsReady(data.preferences_summary, activeGenMode);
              setActiveGenMode('none');
              setIsOpen(false);
              setPreferences('');
              setMessages([{ role: 'assistant', content: 'Hi! I am FitPal Assist 🤖 Do you have any questions about the weekly plan, or would you like me to replace something for you?' }]);
            }, 2500);
          }
        }
      } catch (err) {
        setMessages([...newMessages, { role: 'assistant', content: 'Something went wrong, but you can start the generation now! 💪' }]);
      } finally {
        setLoading(false);
      }
      return;
    }

    await doChatRequest(newMessages);
  };

  const handleGenerateWithPrefs = () => {
    if (onPrefsReady) onPrefsReady(preferences, activeGenMode);
    setActiveGenMode('none');
    setPreferences('');
    setIsOpen(false);
    setMessages([{ role: 'assistant', content: 'Hi! I am FitPal Assist 🤖 Do you have any questions about the weekly plan, or would you like me to replace something for you?' }]);
  };

  const handleSkipAndGenerate = () => {
    if (onPrefsReady) onPrefsReady('', activeGenMode);
    setActiveGenMode('none');
    setPreferences('');
    setIsOpen(false);
    setMessages([{ role: 'assistant', content: 'Hi! I am FitPal Assist 🤖 Do you have any questions about the weekly plan, or would you like me to replace something for you?' }]);
  };

  const handleClose = () => {
    setIsOpen(false);
    if (activeGenMode !== 'none') {
      if (onPrefsReady) onPrefsReady(null, activeGenMode); // null = cancelled
      setActiveGenMode('none');
      setPreferences('');
      setMessages([{ role: 'assistant', content: 'Hi! I am FitPal Assist 🤖 Do you have any questions about the weekly plan, or would you like me to replace something for you?' }]);
    }
  };

  // Check-in state: 'initial' | 'awaiting_skipped' | 'workout' | 'done'
  const [checkinStep, setCheckinStep] = useState('initial');

  // Get today's meal names
  const getTodayMeals = () => {
    if (!dietPlan?.days) return [];
    const todayIdx = getCurrentDayIndex();
    return dietPlan.days[todayIdx]?.meals || [];
  };

  // Parse which meals were skipped from user text
  const parseSkippedMeals = (text) => {
    const meals = getTodayMeals();
    const lower = text.toLowerCase();
    const skippedIndices = [];

    // Position-based keywords: users say "breakfast" meaning meal #1, etc.
    const positionKeywords = [
      ['breakfast', 'frokost', 'morning', 'morgen', 'meal 1'],
      ['lunch', 'lunsj', 'middag', 'noon', 'meal 2'],
      ['dinner', 'middag', 'supper', 'kveldsmat', 'evening meal', 'meal 3'],
      ['snack', 'mellommåltid', 'dessert', 'evening snack', 'kveldssnack', 'meal 4'],
      ['snack 2', 'meal 5'],
    ];

    meals.forEach((meal, idx) => {
      const mealName = (meal.name || '').toLowerCase();
      
      // 1. Match by position keywords (breakfast = first meal, etc.)
      const keywords = positionKeywords[idx] || [];
      const matchedByPosition = keywords.some(kw => lower.includes(kw));
      
      // 2. Match by actual meal name (e.g. "pancakes", "salmon")
      const mealWords = mealName.split(/\s+/).filter(w => w.length > 3);
      const matchedByName = mealWords.some(word => lower.includes(word));

      if (matchedByPosition || matchedByName) {
        skippedIndices.push(idx);
      }
    });
    return skippedIndices;
  };

  // Check-in button handlers
  const handleCheckinMeals = (allEaten) => {
    const todayIdx = getCurrentDayIndex();
    if (allEaten) {
      if (onCheckMeals) onCheckMeals(todayIdx);
      setMessages(prev => [
        ...prev,
        { role: 'user', content: 'Yes, I ate all my meals! ✅' },
        { role: 'assistant', content: '✅ Awesome! All meals checked off for today! Keep it up! 💪' }
      ]);
      if (isTodayTrainingDay()) {
        setCheckinStep('workout');
      } else {
        setCheckinStep('done');
        localStorage.setItem('fitpal_last_checkin', new Date().toDateString());
      }
    } else {
      const meals = getTodayMeals();
      setMessages(prev => [
        ...prev,
        { role: 'user', content: 'I skipped some meals' },
        { role: 'assistant', content: '📝 Which meal(s) did you skip? E.g. "breakfast" or "lunch and snack"' }
      ]);
      setCheckinStep('awaiting_skipped');
    }
  };

  // Handle user typing which meals were skipped
  const handleSkippedResponse = (userText) => {
    const todayIdx = getCurrentDayIndex();
    const meals = getTodayMeals();
    const skippedIndices = parseSkippedMeals(userText);
    
    // Check all meals EXCEPT the skipped ones
    const eatenIndices = meals.map((_, idx) => idx).filter(idx => !skippedIndices.includes(idx));
    if (onCheckSpecificMeals) {
      onCheckSpecificMeals(todayIdx, eatenIndices);
    }

    const skippedNames = skippedIndices.map(i => meals[i]?.name || `Meal ${i+1}`).join(', ');
    const eatenCount = eatenIndices.length;
    const totalCount = meals.length;

    setMessages(prev => [
      ...prev,
      { role: 'assistant', content: skippedIndices.length > 0
        ? `✅ Got it! Checked off ${eatenCount}/${totalCount} meals (skipped: ${skippedNames}). Try to catch up tomorrow! 💪`
        : `✅ Hmm, I couldn't match any meal names. I've checked all ${totalCount} meals for you! 💪` }
    ]);

    // If no matches, just check all
    if (skippedIndices.length === 0 && onCheckMeals) {
      onCheckMeals(todayIdx);
    }

    if (isTodayTrainingDay()) {
      setCheckinStep('workout');
    } else {
      setCheckinStep('done');
      localStorage.setItem('fitpal_last_checkin', new Date().toDateString());
    }
  };

  const handleCheckinWorkout = (trained) => {
    const todayIdx = getCurrentDayIndex();
    if (trained && onCheckWorkout) {
      onCheckWorkout(todayIdx);
    }
    const response = trained
      ? '🔥 Great job crushing your workout! Recovery starts now! 💪'
      : '💤 Rest is important too. Get back at it next session!';
    setMessages(prev => [
      ...prev,
      { role: 'user', content: trained ? 'Yes, I trained today! 💪' : 'I skipped today\'s workout' },
      { role: 'assistant', content: response }
    ]);
    setCheckinStep('done');
    localStorage.setItem('fitpal_last_checkin', new Date().toDateString());
  };

  const dismissCheckin = () => {
    localStorage.setItem('fitpal_last_checkin', new Date().toDateString());
    setCheckinMode(false);
    setCheckinStep('initial');
    setMessages([{ role: 'assistant', content: 'Hi! I am FitPal Assist 🤖 Do you have any questions about the weekly plan, or would you like me to replace something for you?' }]);
  };

  const checkinBtnStyle = (color) => ({
    flex: 1, padding: '0.7rem 0.5rem', borderRadius: '10px',
    background: color === 'green' ? 'rgba(76,175,80,0.2)' : color === 'blue' ? 'rgba(33,150,243,0.2)' : 'rgba(244,67,54,0.2)',
    border: `1px solid ${color === 'green' ? 'rgba(76,175,80,0.4)' : color === 'blue' ? 'rgba(33,150,243,0.4)' : 'rgba(244,67,54,0.4)'}`,
    color: color === 'green' ? '#81c784' : color === 'blue' ? '#64b5f6' : '#e57373',
    cursor: 'pointer', fontSize: '0.8rem', fontWeight: 'bold',
    transition: 'all 0.2s',
  });

  return (
    <>
      <button className="chat-fab" onClick={() => isOpen ? handleClose() : setIsOpen(true)}>
        {isOpen ? '✕' : '💬'}
      </button>

      {isOpen && (
        <div className="chat-window glass-panel">
          <div className="chat-header">
            <h3 style={{margin: 0, fontSize: '1.2rem'}}>
              {checkinMode ? '📋 Daily Check-in' : activeGenMode !== 'none' ? `🤖 FitPal AI ${activeGenMode === 'diet' ? 'Diet' : 'Workout'} Assistant` : 'FitPal Assist'}
            </h3>
            {activeGenMode !== 'none' && !checkinMode && (
              <p style={{margin: '0.2rem 0 0', fontSize: '0.75rem', color: 'var(--text-secondary)', opacity: 0.7}}>
                Tell me your preferences for this week
              </p>
            )}
          </div>
          <div className="chat-body">
            {messages.map((msg, idx) => (
              <div key={idx} className={`chat-message ${msg.role}`}>
                <div className="chat-bubble" style={{whiteSpace: 'pre-line'}}>
                  {msg.content}
                </div>
              </div>
            ))}
            {loading && (
              <div className="chat-message assistant">
                <div className="chat-bubble typing">Thinking...</div>
              </div>
            )}
            <div ref={messagesEndRef} />
          </div>

          {/* Daily check-in quick-reply buttons */}
          {checkinMode && !loading && (
            <div style={{padding: '0.5rem 1rem', borderTop: '1px solid var(--border)', display: 'flex', flexDirection: 'column', gap: '0.5rem'}}>
              
              {/* Step 1: Meals question */}
              {checkinStep === 'initial' && (
                <>
                  <div style={{display: 'flex', gap: '0.5rem'}}>
                    <button style={checkinBtnStyle('green')} onClick={() => handleCheckinMeals(true)}>
                      ✅ All meals eaten
                    </button>
                    <button style={checkinBtnStyle('red')} onClick={() => handleCheckinMeals(false)}>
                      ❌ Skipped some
                    </button>
                  </div>
                </>
              )}

              {/* Step 2: Waiting for user to type which meals were skipped */}
              {checkinStep === 'awaiting_skipped' && (
                <p style={{fontSize: '0.75rem', color: 'var(--text-secondary)', margin: '0.2rem 0', textAlign: 'center'}}>
                  ⌨️ Type the meal(s) you skipped below...
                </p>
              )}

              {/* Step 3: Workout question */}
              {checkinStep === 'workout' && (
                <div style={{display: 'flex', gap: '0.5rem'}}>
                  <button style={checkinBtnStyle('green')} onClick={() => handleCheckinWorkout(true)}>
                    🏋️ Yes, I trained!
                  </button>
                  <button style={checkinBtnStyle('red')} onClick={() => handleCheckinWorkout(false)}>
                    💤 Skipped workout
                  </button>
                </div>
              )}

              {/* Step done: Dismiss */}
              {checkinStep === 'done' && (
                <button style={checkinBtnStyle('blue')} onClick={dismissCheckin}>
                  👍 Done — close check-in
                </button>
              )}

              {checkinStep !== 'done' && (
                <button 
                  onClick={dismissCheckin}
                  style={{padding: '0.5rem', borderRadius: '8px', background: 'transparent', border: '1px solid var(--border)', color: 'var(--text-secondary)', cursor: 'pointer', fontSize: '0.75rem'}}
                >
                  Dismiss for today
                </button>
              )}
            </div>
          )}

          {/* Matplan action-knapper */}
          {activeGenMode !== 'none' && !checkinMode && !loading && messages.length > 0 && !preferences && (
            <div style={{padding: '0.5rem 1rem', display: 'flex', gap: '0.5rem', borderTop: '1px solid var(--border)'}}>
              {preferences ? (
                <button 
                  onClick={handleGenerateWithPrefs}
                  style={{
                    flex: 1, padding: '0.7rem', borderRadius: '10px',
                    background: 'linear-gradient(45deg, var(--accent), var(--danger))',
                    border: 'none', color: 'white', fontWeight: 'bold',
                    cursor: 'pointer', fontSize: '0.85rem'
                  }}
                >🚀 Generate with My Preferences</button>
              ) : (
                <button 
                  onClick={handleSkipAndGenerate}
                  style={{
                    flex: 1, padding: '0.7rem', borderRadius: '10px',
                    background: 'var(--border)',
                    border: '1px solid var(--border)',
                    color: 'var(--text-secondary)', cursor: 'pointer', fontSize: '0.85rem'
                  }}
                >⏩ Skip — Generate Now</button>
              )}
            </div>
          )}

          <form className="chat-input" onSubmit={sendMessage} style={{ position: 'relative', display: 'flex', alignItems: 'center' }}>
            <input 
              type="file" 
              ref={fileInputRef} 
              style={{ display: 'none' }} 
              accept="image/*,application/pdf,.doc,.docx,.txt"
              onChange={handleFileUpload}
            />
            <button 
              type="button" 
              onClick={() => fileInputRef.current.click()} 
              disabled={loading || !!preferences}
              style={{
                background: 'transparent',
                border: 'none',
                color: 'var(--text-secondary)',
                fontSize: '1.2rem',
                cursor: 'pointer',
                padding: '0.5rem',
                display: 'flex',
                alignItems: 'center',
                justifyContent: 'center'
              }}
              title="Attach health document (PDF, Image, Text)"
            >
              📎
            </button>
            <input 
              type="text" 
              placeholder={checkinMode ? "Or type a message..." : preferences ? "Generating..." : (activeGenMode === 'diet' ? "E.g. I love salmon..." : activeGenMode === 'workout' ? "E.g. Rest on Tuesday" : "Ask or attach document...")}
              value={input}
              onChange={(e) => setInput(e.target.value)}
              disabled={!!preferences}
              style={{ flex: 1, border: 'none', background: 'transparent' }}
            />
            <button type="submit" disabled={loading || !!preferences}>→</button>
          </form>
        </div>
      )}
    </>
  );
}

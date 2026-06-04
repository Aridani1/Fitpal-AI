import React, { useState, useEffect } from 'react';
import { LineChart, Line, XAxis, YAxis, CartesianGrid, Tooltip, ResponsiveContainer, ReferenceLine } from 'recharts';

export default function ProgressDashboard({ pendingNextWeek, currentWeek, onWeightLoggedAndContinue }) {
  const [progressData, setProgressData] = useState(null);
  const [loading, setLoading] = useState(true);
  const [newWeight, setNewWeight] = useState('');
  const [weightJustLogged, setWeightJustLogged] = useState(false);

  const fetchProgress = async () => {
    try {
      const token = localStorage.getItem('token');
      const res = await fetch('http://localhost:8000/api/progress', {
        headers: { 'Authorization': `Bearer ${token}` }
      });
      if (res.ok) {
        const data = await res.json();
        setProgressData(data);
      }
    } catch (e) {
      console.error(e);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    fetchProgress();
  }, []);

  const handleLogWeight = async () => {
    if (!newWeight) return;
    try {
      const token = localStorage.getItem('token');
      const res = await fetch('http://localhost:8000/api/progress/log', {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          'Authorization': `Bearer ${token}`
        },
        body: JSON.stringify({ weight: parseFloat(newWeight) })
      });
      if (res.ok) {
        setNewWeight('');
        setWeightJustLogged(true);
        fetchProgress();
      }
    } catch (e) {
      console.error(e);
    }
  };



  if (loading) return <div className="glass-panel" style={{textAlign: 'center', padding: '2rem'}}><span className="loader"></span></div>;

  if (!progressData || !progressData.has_target) {
    return (
      <div className="glass-panel" style={{textAlign: 'center', padding: '3rem 1rem'}}>
        <h2>📈 Progress Dashboard</h2>
        <p style={{color: 'var(--text-secondary)'}}>No target weight set. Go to Profile and generate a plan first!</p>
      </div>
    );
  }

  // Finn totalWeeks. Hent fra profile cache, ellers 12.
  const profileWeeks = localStorage.getItem('fitpal_plan_weeks');
  const totalWeeks = parseInt(profileWeeks || '12');

  const wDiff = progressData.start_weight - progressData.target_weight;
  const isLoss = wDiff > 0;
  const weeklyDelta = wDiff / totalWeeks;

  // Bygge data for graf
  const chartData = [];
  chartData.push({ 
    date: 'Start', 
    weight: progressData.start_weight,
    expected: progressData.start_weight
  });

  for (let i = 1; i <= totalWeeks; i++) {
    const isLogged = i <= progressData.logs.length;
    chartData.push({
      date: `Week ${i}`,
      weight: isLogged ? progressData.logs[i-1].weight : null,
      expected: parseFloat((progressData.start_weight - (weeklyDelta * i)).toFixed(1))
    });
  }
  
  // Finn nyeste vekt
  const currentWeight = progressData.logs.length > 0 
    ? progressData.logs[progressData.logs.length - 1].weight 
    : progressData.start_weight;

  return (
    <div className="glass-panel">
      <h2 className="section-title" style={{marginBottom: '1.5rem'}}>📈 Progress Dashboard</h2>
      
      <div style={{display: 'flex', justifyContent: 'space-around', background: 'rgba(0,0,0,0.2)', padding: '1.5rem', borderRadius: '12px', marginBottom: '2rem'}}>
        <div style={{textAlign: 'center'}}>
          <div style={{fontSize: '0.9rem', color: 'var(--text-secondary)'}}>Start Weight</div>
          <div style={{fontSize: '1.8rem', fontWeight: 'bold'}}>{progressData.start_weight} kg</div>
        </div>
        <div style={{textAlign: 'center'}}>
          <div style={{fontSize: '0.9rem', color: 'var(--text-secondary)'}}>Latest Measurement</div>
          <div style={{fontSize: '1.8rem', fontWeight: 'bold', color: 'var(--accent-glow)'}}>{currentWeight} kg</div>
        </div>
        <div style={{textAlign: 'center'}}>
          <div style={{fontSize: '0.9rem', color: 'var(--text-secondary)'}}>Target Weight</div>
          <div style={{fontSize: '1.8rem', fontWeight: 'bold', color: '#81c784'}}>{progressData.target_weight} kg</div>
        </div>
      </div>

      <div style={{height: '350px', width: '100%', marginBottom: '2rem'}}>
        <ResponsiveContainer width="100%" height="100%">
          <LineChart data={chartData} margin={{ top: 20, right: 30, left: 10, bottom: 5 }}>
            <CartesianGrid strokeDasharray="3 3" stroke="rgba(255,255,255,0.1)" />
            <XAxis dataKey="date" stroke="rgba(255,255,255,0.5)" />
            <YAxis domain={['dataMin - 2', 'dataMax + 2']} stroke="rgba(255,255,255,0.5)" />
            <Tooltip contentStyle={{backgroundColor: '#1a1a2e', borderColor: 'rgba(255,255,255,0.1)', borderRadius: '8px'}} />
            <ReferenceLine y={progressData.target_weight} label="Target Weight" stroke="#81c784" strokeDasharray="3 3" />
            <Line type="monotone" name="Expected plan" dataKey="expected" stroke="rgba(255, 255, 255, 0.4)" strokeWidth={2} strokeDasharray="5 5" activeDot={false} dot={false} />
            <Line type="monotone" name="Actual weight" dataKey="weight" stroke="#4fc3f7" strokeWidth={3} activeDot={{ r: 8, fill: '#4fc3f7' }} dot={{ r: 5, fill: '#4fc3f7', stroke: '#4fc3f7' }} connectNulls={true} />
          </LineChart>
        </ResponsiveContainer>
      </div>

      <div style={{background: 'rgba(255,255,255,0.03)', padding: '1.5rem', borderRadius: '12px', border: '1px solid rgba(255,255,255,0.1)'}}>
        <h3 style={{marginBottom: '1rem'}}>Log Weekly Result</h3>
        <div style={{display: 'flex', gap: '1rem'}}>
          <input 
            type="number" 
            placeholder="Today's bodyweight (kg)" 
            value={newWeight}
            onChange={(e) => setNewWeight(e.target.value)}
            style={{flex: 1, padding: '0.8rem', background: 'rgba(0,0,0,0.3)', border: '1px solid var(--glass-border)', color: 'white', borderRadius: '8px'}}
          />
          <button className="generate-btn" onClick={handleLogWeight} style={{margin: 0, width: 'auto', padding: '0.8rem 2rem'}}>
            Save to Database
          </button>
        </div>
      </div>

      {/* PENDING NEXT WEEK BANNER */}
      {pendingNextWeek && !weightJustLogged && (
        <div style={{
          background: 'linear-gradient(135deg, rgba(224, 64, 251, 0.15), rgba(124, 77, 255, 0.15))',
          border: '2px solid rgba(224, 64, 251, 0.5)',
          borderRadius: '16px',
          padding: '1.5rem',
          marginTop: '1.5rem',
          textAlign: 'center',
          animation: 'pulse 2s ease-in-out infinite'
        }}>
          <h3 style={{margin: '0 0 0.5rem 0', color: '#e040fb', fontSize: '1.2rem'}}>⚖️ Log your weight for Week {currentWeek}</h3>
          <p style={{color: 'var(--text-secondary)', margin: 0}}>Enter your weight above and click "Save" to unlock the next step.</p>
        </div>
      )}

      {/* CONTINUE TO GENERATE BUTTON */}
      {pendingNextWeek && weightJustLogged && (
        <div style={{
          background: 'linear-gradient(135deg, rgba(129, 199, 132, 0.15), rgba(76, 175, 80, 0.15))',
          border: '2px solid rgba(129, 199, 132, 0.5)',
          borderRadius: '16px',
          padding: '2rem',
          marginTop: '1.5rem',
          textAlign: 'center'
        }}>
          <h3 style={{margin: '0 0 0.5rem 0', color: '#81c784', fontSize: '1.3rem'}}>✅ Weight logged!</h3>
          <p style={{color: 'var(--text-secondary)', marginBottom: '1.5rem'}}>Great! Now we can generate an optimized diet plan for Week {(currentWeek || 0) + 1} based on your new weight.</p>
          <button 
            className="generate-btn"
            onClick={onWeightLoggedAndContinue}
            style={{
              margin: 0,
              background: 'linear-gradient(45deg, #81c784, #4caf50)',
              border: 'none',
              color: 'white',
              padding: '1rem 2.5rem',
              fontSize: '1.1rem',
              fontWeight: 'bold',
              borderRadius: '12px',
              boxShadow: '0 4px 15px rgba(129, 199, 132, 0.4)',
              cursor: 'pointer'
            }}
          >
            🚀 Continue to Diet Plan for Week {(currentWeek || 0) + 1}
          </button>
        </div>
      )}
    </div>
  );
}

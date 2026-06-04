import { useState } from 'react';
import { useNavigate, Link } from 'react-router-dom';

export default function Login({ setAuth }) {
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(false);
  const navigate = useNavigate();

  const handleLogin = async (e) => {
    e.preventDefault();
    setLoading(true);
    setError('');

    try {
      const response = await fetch('http://localhost:8000/api/login', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ email, password })
      });

      if (!response.ok) {
        const errData = await response.json();
        setError(errData.detail || 'Login failed');
        return;
      }

      const data = await response.json();
      // Clear any stale plan data from a previous user session before switching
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
      localStorage.setItem('token', data.access_token);
      setAuth(true);
      navigate('/');
    } catch (err) {
      setError("Could not connect to API server (Is backend running?)");
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="app-container" style={{ display: 'flex', justifyContent: 'center', alignItems: 'center', minHeight: '80vh' }}>
      <div className="glass-panel" style={{ maxWidth: '450px', width: '100%', textAlign: 'center', padding: '3rem 2rem' }}>
        <h2 className="title" style={{ fontSize: '2.8rem' }}>FitPal</h2>
        <p className="subtitle" style={{ marginBottom: '2.5rem' }}>Welcome back. Log in to your AI.</p>
        
        {error && <div style={{ color: '#ff4d4d', marginBottom: '1.5rem', padding: '0.8rem', background: 'rgba(255,0,0,0.1)', borderRadius: '12px' }}>{error}</div>}
        
        <form onSubmit={handleLogin} style={{ display: 'flex', flexDirection: 'column', gap: '1.2rem' }}>
          <input 
            type="email" 
            placeholder="Email Address" 
            value={email} 
            onChange={e => setEmail(e.target.value)} 
            required 
          />
          <input 
            type="password" 
            placeholder="Password" 
            value={password} 
            onChange={e => setPassword(e.target.value)} 
            required 
          />
          <button type="submit" className="generate-btn" disabled={loading} style={{ marginTop: '1rem' }}>
            {loading ? <span className="loader"></span> : 'Log In'}
          </button>
        </form>
        
        <p style={{ marginTop: '2rem', color: 'var(--text-secondary)' }}>
          Don't have an account?{' '}
          <Link to="/register" style={{ color: 'var(--accent-color)', textDecoration: 'none', fontWeight: '600' }}>
            Register here
          </Link>
        </p>
      </div>
    </div>
  );
}

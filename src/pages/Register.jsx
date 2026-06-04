import { useState } from 'react';
import { useNavigate, Link } from 'react-router-dom';

export default function Register() {
  const [email, setEmail] = useState('');
  const [name, setName] = useState('');
  const [password, setPassword] = useState('');
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(false);
  const navigate = useNavigate();

  const handleRegister = async (e) => {
    e.preventDefault();
    setLoading(true);
    setError('');

    try {
      const response = await fetch('http://localhost:8000/api/register', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ email, password, name: name || null })
      });

      if (!response.ok) {
        const errData = await response.json();
        setError(errData.detail || 'Registration failed (Email might already exist)');
        return;
      }

      alert("🎉 Your account has been created! You can log in now.");
      navigate('/login');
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
        <p className="subtitle" style={{ marginBottom: '2.5rem' }}>Create a personal AI profile.</p>
        
        {error && <div style={{ color: '#ff4d4d', marginBottom: '1.5rem', padding: '0.8rem', background: 'rgba(255,0,0,0.1)', borderRadius: '12px' }}>{error}</div>}
        
        <form onSubmit={handleRegister} style={{ display: 'flex', flexDirection: 'column', gap: '1.2rem' }}>
          <input 
            type="text" 
            placeholder="Your First Name (So the AI knows what to call you)" 
            value={name} 
            onChange={e => setName(e.target.value)} 
            required
          />
          <input 
            type="email" 
            placeholder="Email Address" 
            value={email} 
            onChange={e => setEmail(e.target.value)} 
            required 
          />
          <input 
            type="password" 
            placeholder="Secret Password" 
            value={password} 
            onChange={e => setPassword(e.target.value)} 
            minLength="6"
            required 
          />
          <button type="submit" className="generate-btn" disabled={loading} style={{ marginTop: '1rem' }}>
            {loading ? <span className="loader"></span> : 'Create Profile'}
          </button>
        </form>
        
        <p style={{ marginTop: '2rem', color: 'var(--text-secondary)' }}>
          Already have an account?{' '}
          <Link to="/login" style={{ color: 'var(--accent-color)', textDecoration: 'none', fontWeight: '600' }}>
            Log in
          </Link>
        </p>
      </div>
    </div>
  );
}

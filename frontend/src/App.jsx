import { useCallback, useEffect, useMemo, useState } from 'react';
import { AlertCircle, ArrowRight, Check, Clock3, ImagePlus, Leaf, LoaderCircle, MapPin, PackageCheck, RefreshCw, ShieldCheck, Sparkles, Truck, Utensils, Users, XCircle } from 'lucide-react';
import { acceptDonation, analyzeFood, apiAssetUrl, claimDonation, createDonation, getDonations, getStats, rejectDonation, updateDonationStatus } from './services/api';

const ACCEPTED = ['image/jpeg', 'image/png', 'image/webp'];
const MAX_BYTES = 10 * 1024 * 1024;
const CATEGORY = { vegetarian: 'Vegetarian', non_vegetarian: 'Non-vegetarian', mixed: 'Mixed', unknown: 'Not sure' };
const STATUS = { OPEN: 'Awaiting NGO', ACCEPTED: 'Accepted', PICKED_UP: 'Picked up', DELIVERED: 'Delivered', REJECTED: 'Declined', EXPIRED: 'Expired' };

function initialForm() {
  return {
    food_name: '', category: '', quantity: '', unit: 'kg', prepared_at: '',
    storage_condition: '', storage_temperature_c: '', handling_continuous: '',
    pickup_location: { address: '' },
    pickup_deadline: '',
    donor_name: '', donor_contact: '', handling_notes: '',
  };
}

function toSubmission(form, resolvedPickupLocation = null) {
  return {
    food_name: form.food_name.trim() || null, category: form.category,
    quantity: Number(form.quantity), unit: form.unit,
    prepared_at: new Date(form.prepared_at).toISOString(),
    storage_condition: form.storage_condition,
    storage_temperature_c: form.storage_temperature_c === '' ? null : Number(form.storage_temperature_c),
    handling_continuous: form.handling_continuous === '' ? null : form.handling_continuous === 'yes',
    pickup_location: resolvedPickupLocation || { address: form.pickup_location.address },
    pickup_deadline: new Date(form.pickup_deadline).toISOString(),
    donor_name: form.donor_name.trim(), donor_contact: form.donor_contact.trim(), handling_notes: form.handling_notes.trim(),
  };
}

export default function App() {
  const [page, setPage] = useState('dashboard');
  const [form, setForm] = useState(initialForm);
  const [image, setImage] = useState(null);
  const [preview, setPreview] = useState('');
  const [analysisResult, setAnalysisResult] = useState(null);
  const [selectedNgoId, setSelectedNgoId] = useState('');
  const [donations, setDonations] = useState([]);
  const [stats, setStats] = useState(null);
  const [loading, setLoading] = useState(false);
  const [actionId, setActionId] = useState('');
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [ngoActor, setNgoActor] = useState('Demo NGO Team');
  const [volunteerActor, setVolunteerActor] = useState('Demo Volunteer');

  const refresh = useCallback(async () => {
    try {
      const [rows, dashboard] = await Promise.all([getDonations(), getStats()]);
      setDonations(rows); setStats(dashboard); setError('');
    } catch (err) { setError(`Could not load dashboard data: ${err.message}`); }
  }, []);
  useEffect(() => { refresh(); }, [refresh]);
  useEffect(() => () => { if (preview) URL.revokeObjectURL(preview); }, [preview]);

  const setField = (key, value) => { setForm((current) => ({ ...current, [key]: value })); setAnalysisResult(null); setSelectedNgoId(''); };
  const setLocationField = (key, value) => { setForm((current) => ({ ...current, pickup_location: { ...current.pickup_location, [key]: value } })); setAnalysisResult(null); setSelectedNgoId(''); };

  function chooseImage(file) {
    setError(''); setAnalysisResult(null); setSelectedNgoId('');
    if (!file) return;
    setImage(null); setPreview('');
    if (!ACCEPTED.includes(file.type)) { setError('Choose a JPG, PNG, or WebP image.'); return; }
    if (file.size > MAX_BYTES) { setError('The image must be 10 MB or smaller.'); return; }
    setImage(file); setPreview(URL.createObjectURL(file));
  }

  async function runAnalysis(event) {
    event.preventDefault(); setLoading(true); setError(''); setNotice(''); setAnalysisResult(null);
    try {
      const result = await analyzeFood({ image, submission: toSubmission(form) });
      setAnalysisResult(result);
      if (result.matches?.[0]) setSelectedNgoId(result.matches[0].ngo_id);
      else setSelectedNgoId('');
    } catch (err) { setError(err.message); }
    finally { setLoading(false); }
  }

  async function submitDonation() {
    if (!analysisResult || !selectedNgoId || !image) return;
    setLoading(true); setError('');
    try {
      const created = await createDonation({ image, imageContentType: image.type, submission: toSubmission(form, analysisResult.resolved_pickup_location), selectedNgoId, analysis: analysisResult.analysis, safety: analysisResult.safety });
      setNotice(`Pickup request ${created.reference} is now open for ${created.matched_ngo.ngo_name}.`);
      setPage('dashboard'); setForm(initialForm()); setImage(null); setPreview(''); setAnalysisResult(null); setSelectedNgoId('');
      await refresh();
    } catch (err) { setError(err.message); }
    finally { setLoading(false); }
  }

  async function act(id, operation) {
    setActionId(id); setError(''); setNotice('');
    try { await operation(); await refresh(); setNotice('Donation status updated.'); }
    catch (err) { setError(err.message); }
    finally { setActionId(''); }
  }

  const activeCount = stats?.active_pickups ?? 0;
  const statCards = useMemo(() => stats ? [
    { label: 'Total donations', value: stats.total_donations, icon: PackageCheck, tone: 'green' },
    { label: 'Awaiting NGO', value: stats.awaiting_acceptance, icon: Clock3, tone: 'gold' },
    { label: 'Active pickups', value: activeCount, icon: Truck, tone: 'blue' },
    { label: 'Delivered', value: stats.completed_deliveries, icon: Leaf, tone: 'green' },
  ] : [], [stats, activeCount]);

  return <main className="page-shell app-shell">
    <header className="topbar">
      <a className="brand" href="#top" onClick={(e) => { e.preventDefault(); setPage('dashboard'); }}><span className="brand-mark"><Leaf size={20} /></span><span>Festive<span className="brand-light">Food Rescue</span></span></a>
      <nav className="main-nav" aria-label="Main navigation">
        <button className={page === 'dashboard' ? 'nav-active' : ''} onClick={() => { setPage('dashboard'); refresh(); }}>Dashboard</button>
        <button className={page === 'donate' ? 'nav-active' : ''} onClick={() => { setPage('donate'); setNotice(''); }}>Donate food <span className="nav-plus">+</span></button>
      </nav>
      <span className="demo-chip"><span className="live-dot" /> Local demo</span>
    </header>

    {notice && <div className="notice-box" role="status"><Check size={17} />{notice}<button onClick={() => setNotice('')} aria-label="Dismiss notice">×</button></div>}
    {error && <div className="error-box app-error" role="alert"><AlertCircle size={18} />{error}<button onClick={() => setError('')} aria-label="Dismiss error">×</button></div>}

    {page === 'dashboard' ? <>
      <section className="dashboard-hero">
        <div><span className="eyebrow"><Sparkles size={14} /> RESCUE DISPATCH</span><h1>Good food, <em>on the move.</em></h1><p>Track every donation from the kitchen to the community table.</p></div>
        <button className="submit-button hero-action" onClick={() => { setPage('donate'); setNotice(''); }}><ImagePlus size={17} /> Start a donation <ArrowRight size={17} /></button>
      </section>
      <section className="stats-grid" aria-label="Donation impact statistics">
        {statCards.map(({ label, value, icon: Icon, tone }) => <article className="stat-card" key={label}><span className={`stat-icon ${tone}`}><Icon size={18} /></span><span className="stat-label">{label}</span><b>{value}</b></article>)}
        <article className="stat-card meals-card"><span className="stat-icon gold"><Users size={18} /></span><span className="stat-label">Estimated meals rescued</span><b>{stats?.estimated_meals_rescued ?? 0}</b><small>Estimate only · 2.5 meals/kg</small></article>
      </section>
      <section className="dashboard-grid">
        <div className="donations-panel">
          <div className="panel-heading"><div><span className="eyebrow muted">LIVE LOCAL RECORDS</span><h2>Donation journey</h2></div><button className="icon-button" onClick={refresh} title="Refresh dashboard"><RefreshCw size={16} /></button></div>
          {donations.length === 0 ? <div className="empty-state"><span className="empty-icon"><Utensils size={22} /></span><h3>Your first rescue starts here.</h3><p>Submit surplus food to see matches and track each pickup through delivery.</p><button className="outline-button" onClick={() => setPage('donate')}>Create a donation <ArrowRight size={15} /></button></div> : <div className="donation-list">
            {donations.map((donation) => <DonationCard key={donation.id} donation={donation} ngoActor={ngoActor} setNgoActor={setNgoActor} volunteerActor={volunteerActor} setVolunteerActor={setVolunteerActor} actionId={actionId} act={act} />)}
          </div>}
        </div>
        <aside className="activity-panel">
          <span className="eyebrow muted">DEMO NETWORK</span><h2>NGO activity</h2><p>Seeded fictional organizations. Capacity and availability are for demonstration.</p>
          {stats?.ngo_activity?.length ? <div className="ngo-activity-list">{stats.ngo_activity.map((ngo) => <div className="ngo-activity" key={ngo.ngo_name}><span className="ngo-dot"><MapPin size={14} /></span><span><b>{ngo.ngo_name.replace('Demo ', '')}</b><small>{ngo.donations} donation{ngo.donations === 1 ? '' : 's'} matched</small></span></div>)}</div> : <div className="activity-empty">NGO activity will appear when a donation is listed.</div>}
          <div className="activity-foot"><ShieldCheck size={15} /> Simulated profiles and demo data.</div>
        </aside>
      </section>
    </> : <>
      <section className="hero donate-hero"><div className="hero-copy"><span className="eyebrow"><Sparkles size={14} /> A LITTLE GOOD GOES A LONG WAY</span><h1>Give your surplus<br />another <em>table.</em></h1><p>Share a few details and we’ll find the nearest demo organizations that can receive it.</p></div><div className="hero-art" aria-hidden="true"><div className="art-orbit orbit-one" /><div className="art-orbit orbit-two" /><div className="art-sun" /><div className="art-card card-back"><span>MADE WITH CARE</span><div className="card-lines" /></div><div className="art-card card-front"><span className="plate"><Utensils size={30} /></span><b>Share a meal.<br />Share a moment.</b><small>Food is better together.</small></div><span className="art-leaf leaf-one">✳</span><span className="art-leaf leaf-two">✦</span></div></section>
      <section className="workspace">
        <div className="section-heading"><div><span className="eyebrow muted">NEW DONATION</span><h2>Tell us about the food</h2></div><span className="required-note"><b>*</b> Required</span></div>
        <div className="form-layout">
          <form className="donation-form" onSubmit={runAnalysis}>
            <label className="field-label">Food photo <b>*</b></label>
            <label className={`upload-box ${preview ? 'has-image' : ''}`} htmlFor="food-image" onDragOver={(e) => e.preventDefault()} onDrop={(e) => { e.preventDefault(); chooseImage(e.dataTransfer.files?.[0]); }}>
              {preview ? <img src={preview} alt="Preview of the food donation" /> : <><span className="upload-icon"><ImagePlus size={23} /></span><strong>Drop a photo here, or <u>browse</u></strong><small>JPG, PNG or WebP · up to 10 MB</small></>}
              <input id="food-image" type="file" accept="image/jpeg,image/png,image/webp" onChange={(e) => chooseImage(e.target.files?.[0])} />{preview && <span className="change-photo">Change photo</span>}
            </label>
            <div className="field-grid">
              <label className="field"><span className="field-label">Food name <small>OPTIONAL</small></span><input value={form.food_name} maxLength="100" placeholder="AI can suggest a name" onChange={(e) => setField('food_name', e.target.value)} /></label>
              <label className="field"><span className="field-label">Food category <b>*</b></span><select required value={form.category} onChange={(e) => setField('category', e.target.value)}><option value="">Choose category</option>{Object.entries(CATEGORY).map(([key, value]) => <option key={key} value={key}>{value}</option>)}</select></label>
            </div>
            <div className="field-grid">
              <label className="field"><span className="field-label">Quantity <b>*</b></span><span className="input-wrap"><input required type="number" min="0.1" max="10000" step="0.1" value={form.quantity} onChange={(e) => setField('quantity', e.target.value)} /><select className="unit-select" value={form.unit} onChange={(e) => setField('unit', e.target.value)}><option value="kg">kg</option><option value="servings">servings</option></select></span></label>
              <label className="field"><span className="field-label">Prepared at <b>*</b></span><span className="input-wrap"><Clock3 size={16} /><input required type="datetime-local" value={form.prepared_at} onChange={(e) => setField('prepared_at', e.target.value)} /></span></label>
            </div>
            <div className="field-grid">
              <label className="field"><span className="field-label">Storage method <b>*</b></span><select required value={form.storage_condition} onChange={(e) => setField('storage_condition', e.target.value)}><option value="">Choose storage method</option><option value="room_temperature">Room temperature</option><option value="refrigerated">Refrigerated</option><option value="kept_hot">Kept hot</option><option value="unknown">Unknown</option></select></label>
              <label className="field"><span className="field-label">Current storage temperature <small>IF KNOWN · °C</small></span><span className="input-wrap"><input type="number" min="-50" max="150" step="0.1" placeholder="e.g. 4" value={form.storage_temperature_c} onChange={(e) => setField('storage_temperature_c', e.target.value)} /></span><small className="temperature-hint">For room temperature, report ambient temperature.</small></label>
            </div>
            <label className="field"><span className="field-label">Conditions maintained continuously since preparation? <b>*</b></span><select required value={form.handling_continuous} onChange={(e) => setField('handling_continuous', e.target.value)}><option value="">Choose one</option><option value="yes">Yes, to the best of my knowledge</option><option value="no">No</option><option value="unknown">I’m not sure</option></select></label>
            <div className="subsection-heading"><span>Pickup details</span><i /></div>
            <label className="field"><span className="field-label">Pickup address <b>*</b></span><input required minLength="5" maxLength="300" value={form.pickup_location.address} onChange={(e) => setLocationField('address', e.target.value)} /></label>
            <p className="field-hint">We’ll locate this address automatically to find nearby demo NGOs. Address lookup © <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noreferrer">OpenStreetMap contributors</a>.</p>
            <label className="field"><span className="field-label">Pickup deadline <b>*</b></span><input required type="datetime-local" value={form.pickup_deadline} onChange={(e) => setField('pickup_deadline', e.target.value)} /></label>
            <div className="subsection-heading"><span>Donor contact</span><i /></div>
            <div className="field-grid">
              <label className="field"><span className="field-label">Your name <b>*</b></span><input required minLength="2" maxLength="100" value={form.donor_name} onChange={(e) => setField('donor_name', e.target.value)} /></label>
              <label className="field"><span className="field-label">Phone or email <b>*</b></span><input required minLength="5" maxLength="100" value={form.donor_contact} onChange={(e) => setField('donor_contact', e.target.value)} /></label>
            </div>
            <label className="field"><span className="field-label">Handling notes <small>OPTIONAL</small></span><textarea rows="3" maxLength="1000" placeholder="Ingredients, packaging, or other handling details…" value={form.handling_notes} onChange={(e) => setField('handling_notes', e.target.value)} /></label>
            <button className="submit-button" type="submit" disabled={loading || !image}>{loading ? <><LoaderCircle className="spin" size={18} /> Assessing donation…</> : <>Analyze food & find NGOs <ArrowRight size={18} /></>}</button>
            <p className="privacy-note"><ShieldCheck size={15} /> Local demo storage. Your image stays on this computer.</p>
          </form>
          <aside className="side-panel">
            {!analysisResult ? <><div className="side-icon"><Sparkles size={22} /></div><span className="eyebrow muted">YOUR RESCUE PLAN</span><h3>One careful step at a time.</h3><p>We’ll identify visible food, screen handling details with deterministic rules, then find a suitable nearby demo NGO.</p><div className="side-divider" /><div className="promise-row"><span><Check size={14} /></span><p><b>AI suggestions stay suggestions</b><br />Confirm the food name and category yourself.</p></div><div className="promise-row"><span><ShieldCheck size={14} /></span><p><b>Screening is not a guarantee</b><br />Missing handling details are flagged for review.</p></div><div className="side-foot"><span className="sparkle">✳</span> Demo NGOs and volunteer profiles are simulated.</div></> : <PreviewResult result={analysisResult} selectedNgoId={selectedNgoId} setSelectedNgoId={setSelectedNgoId} loading={loading} onConfirm={submitDonation} />}
          </aside>
        </div>
      </section>
    </>}
    <footer><span>Festive Food Rescue</span><span>Local demo · fictional NGO records · not a food-safety certification</span></footer>
  </main>;
}

function PreviewResult({ result, selectedNgoId, setSelectedNgoId, loading, onConfirm }) {
  const { analysis, safety, matches } = result;
  return <div className="results" aria-live="polite">
    <div className="result-top"><span className="result-icon"><Check size={18} /></span><span className="eyebrow muted">RESCUE ASSESSMENT</span></div>
    <h3>Review before sharing</h3>
    {analysis.is_mock && <div className="mock-banner"><AlertCircle size={16} /> Simulated food analysis — the mock provider did not inspect the photo.</div>}
    {analysis.items.length ? analysis.items.map((item, index) => <article className="food-item" key={`${item.name}-${index}`}><div className="item-heading"><b>{item.name}</b><span className="confidence">{Math.round(item.confidence * 100)}% confidence</span></div><span className="category-pill">{item.category.replace('_', ' ')}</span>{item.visible_observations?.map((observation) => <p key={observation}>{observation}</p>)}{item.possible_ingredients?.length > 0 && <p><b>Possible ingredients:</b> {item.possible_ingredients.join(', ')}</p>}<p><b>Possible allergens:</b> {item.possible_allergens?.length ? item.possible_allergens.join(', ') : 'Cannot be ruled out from appearance'}</p>{item.estimated_quantity_kg != null && <p><b>Visual quantity estimate:</b> {item.estimated_quantity_kg} kg</p>}{item.estimated_servings != null && <p><b>Possible servings:</b> {item.estimated_servings}</p>}<p className="uncertainty-text">{analysis.uncertainty}</p></article>) : <p className="uncertainty-text">The image analysis did not identify a dish with enough confidence. Please check the photo and your food details.</p>}
    <div className={`safety-panel ${safety.status.toLowerCase()}`}><div><ShieldCheck size={17} /><b>{safety.status.replaceAll('_', ' ')}</b></div>{safety.reasons.map((reason) => <p key={reason}>{reason}</p>)}{safety.warnings.map((warning) => <p className="safety-warning" key={warning}><AlertCircle size={14} />{warning}</p>)}{safety.required_action && <p className="required-action">Action: {safety.required_action}</p>}<small>{safety.guidance_scope}</small></div>
    {matches.length > 0 ? <><h4 className="match-heading">Choose a demo NGO</h4><div className="match-options">{matches.map((match) => <label className={`match-option ${selectedNgoId === match.ngo_id ? 'selected' : ''}`} key={match.ngo_id}><input type="radio" name="ngo" value={match.ngo_id} checked={selectedNgoId === match.ngo_id} onChange={() => setSelectedNgoId(match.ngo_id)} /><span className="match-name">{match.ngo_name}</span><small>{match.distance_km} km · up to {match.available_capacity_kg} kg capacity</small><ul>{match.reasons.map((reason) => <li key={reason}>{reason}</li>)}</ul></label>)}</div><p className="confirm-note"><ShieldCheck size={16} /> Confirming creates an OPEN request for your selected NGO. They must accept it before a volunteer can claim it.</p><button className="submit-button" disabled={loading || safety.status !== 'ELIGIBLE_FOR_MATCHING' || !selectedNgoId} onClick={onConfirm}>{loading ? <LoaderCircle className="spin" size={18} /> : <>Confirm pickup request <ArrowRight size={17} /></>}</button></> : <div className="no-match"><XCircle size={18} /><span>{safety.status === 'ELIGIBLE_FOR_MATCHING' ? 'No suitable demo NGO meets your distance, hours, capacity, and food-category needs.' : 'Resolve the safety review before this donation can be matched.'}</span></div>}
  </div>;
}

function DonationCard({ donation, ngoActor, setNgoActor, volunteerActor, setVolunteerActor, actionId, act }) {
  const [imageFailed, setImageFailed] = useState(false);
  const step = { OPEN: 1, ACCEPTED: 2, PICKED_UP: 3, DELIVERED: 4 }[donation.status] || 0;
  const steps = ['Prepared', 'Listed', 'Allocated', 'Picked Up', 'Delivered'];
  const quantity = `${donation.submission.quantity} ${donation.submission.unit}`;
  return <article className="donation-card">
    <div className="donation-card-head">{donation.image_url && !imageFailed ? <img className="donation-thumb" src={apiAssetUrl(donation.image_url)} alt="Donated food" onError={() => setImageFailed(true)} /> : <span className="donation-thumb placeholder" title={imageFailed ? 'Image temporarily unavailable' : 'Food image'}><Utensils size={19} /></span>}<div className="donation-title"><span>{donation.reference}</span><h3>{donation.submission.food_name || donation.analysis.items[0]?.name || 'Food donation'}</h3><small>{quantity} · {CATEGORY[donation.submission.category]}{donation.analysis.is_mock ? ' · simulated analysis' : ''}</small></div><span className={`status-pill status-${donation.status.toLowerCase()}`}>{STATUS[donation.status]}</span></div>
    <div className="journey" aria-label={`Donation status ${donation.status}`}>{steps.map((label, index) => <div className={`journey-step ${step >= index ? 'done' : ''} ${step === index ? 'current' : ''}`} key={label}><span>{step > index ? <Check size={11} /> : index + 1}</span><small>{label}</small></div>)}</div>
    <div className="donation-meta"><span><MapPin size={14} />{donation.submission.pickup_location.address}</span><span><Clock3 size={14} />By {new Date(donation.submission.pickup_deadline).toLocaleString()}</span></div>
    <details className="donation-details"><summary>Pickup details, match reasons & activity</summary><div className="detail-grid"><div><b>Matched NGO</b><p>{donation.matched_ngo.ngo_name}</p><p>{donation.matched_ngo.distance_km} km away</p><ul>{donation.matched_ngo.reasons.map((reason) => <li key={reason}>{reason}</li>)}</ul></div><div><b>Safety screen</b><p>{donation.safety.status.replaceAll('_', ' ')}</p>{donation.safety.warnings.map((warning) => <p className="detail-warning" key={warning}>{warning}</p>)}{donation.volunteer && <p>Simulated volunteer: {donation.volunteer.name}</p>}</div></div><pre className="brief-text">{donation.pickup_brief}</pre><div className="event-list">{donation.events.map((event, index) => <p key={`${event.at}-${index}`}><b>{event.status}</b> · {event.actor} · {new Date(event.at).toLocaleString()}{event.detail ? ` — ${event.detail}` : ''}</p>)}</div></details>
    {donation.status === 'OPEN' && <div className="action-row"><label>Demo NGO actor<input value={ngoActor} onChange={(e) => setNgoActor(e.target.value)} /></label><button className="small-action primary" disabled={actionId === donation.id || !ngoActor.trim()} onClick={() => act(donation.id, () => acceptDonation(donation.id, donation.matched_ngo.ngo_id, ngoActor))}>{actionId === donation.id ? 'Saving…' : 'Accept request'}</button><button className="small-action danger" disabled={actionId === donation.id} onClick={() => act(donation.id, () => rejectDonation(donation.id, donation.matched_ngo.ngo_id, ngoActor, 'Demo NGO declined this request'))}>Decline</button></div>}
    {donation.status === 'ACCEPTED' && <div className="action-row"><label>Simulated volunteer<input value={volunteerActor} onChange={(e) => setVolunteerActor(e.target.value)} /></label><button className="small-action primary" disabled={actionId === donation.id || !volunteerActor.trim()} onClick={() => act(donation.id, () => claimDonation(donation.id, volunteerActor, 'demo-volunteer@example.invalid'))}>Claim pickup</button></div>}
    {donation.status === 'ACCEPTED' && donation.volunteer && <div className="action-row"><span className="claimed-note">Claimed by simulated volunteer {donation.volunteer.name}</span><button className="small-action primary" disabled={actionId === donation.id} onClick={() => act(donation.id, () => updateDonationStatus(donation.id, donation.volunteer.name, 'PICKED_UP'))}>Mark picked up</button></div>}
    {donation.status === 'PICKED_UP' && <div className="action-row"><span className="claimed-note">In transit with {donation.volunteer?.name}</span><button className="small-action primary" disabled={actionId === donation.id} onClick={() => act(donation.id, () => updateDonationStatus(donation.id, donation.volunteer.name, 'DELIVERED'))}>Mark delivered</button></div>}
  </article>;
}

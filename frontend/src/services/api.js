const API_BASE = import.meta.env.VITE_API_BASE_URL || 'http://localhost:8000';
export const apiAssetUrl = (path) => `${API_BASE}${path}`;

async function request(path, options = {}) {
  const response = await fetch(`${API_BASE}${path}`, options);
  const payload = await response.json().catch(() => ({}));
  if (!response.ok) {
    const detail = payload.detail;
    throw new Error(typeof detail === 'string' ? detail : detail?.message || JSON.stringify(detail) || 'Request failed.');
  }
  return payload;
}

export async function analyzeFood({ image, submission }) {
  const form = new FormData();
  form.append('image', image);
  form.append('submission_json', JSON.stringify(submission));
  return request('/api/rescue/analyze', { method: 'POST', body: form });
}

export async function createDonation({ image, imageContentType, submission, selectedNgoId, analysis, safety }) {
  const imageData = await new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onerror = () => reject(new Error('Could not read the selected image.'));
    reader.onload = () => resolve(String(reader.result).split(',', 2)[1]);
    reader.readAsDataURL(image);
  });
  return request('/api/rescue/donations', {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ submission, image_data: imageData, image_content_type: imageContentType, selected_ngo_id: selectedNgoId, analysis, safety }),
  });
}

export const getDonations = () => request('/api/rescue/donations');
export const getStats = () => request('/api/rescue/dashboard/stats');
export const getNgos = () => request('/api/rescue/ngos');
export const getMatches = (id) => request(`/api/rescue/donations/${id}/matches`);

export const acceptDonation = (id, ngoId, actorName) => request(`/api/rescue/donations/${id}/accept`, {
  method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ ngo_id: ngoId, actor_name: actorName }),
});
export const rejectDonation = (id, ngoId, actorName, reason) => request(`/api/rescue/donations/${id}/reject?reason=${encodeURIComponent(reason)}`, {
  method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ ngo_id: ngoId, actor_name: actorName }),
});
export const claimDonation = (id, actorName, actorContact) => request(`/api/rescue/donations/${id}/claim`, {
  method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ actor_name: actorName, actor_contact: actorContact }),
});
export const updateDonationStatus = (id, actorName, targetStatus) => request(`/api/rescue/donations/${id}/status`, {
  method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ actor_name: actorName, target_status: targetStatus }),
});

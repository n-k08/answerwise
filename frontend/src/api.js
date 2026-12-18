import axios from 'axios';
export const api = axios.create({ baseURL: '/api', withCredentials: true });
export function errorMessage(error) {
  const detail = error.response?.data?.detail;
  if (Array.isArray(detail)) return detail.map(d => `${d.loc.slice(1).join(' ')}: ${d.msg}`).join('. ');
  return typeof detail === 'string' ? detail : error.message || 'Something went wrong. Please try again.';
}

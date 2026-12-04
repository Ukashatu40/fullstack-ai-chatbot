// Apply the saved theme before first paint to avoid a flash. Kept as a file
// (not inline) so the production Content-Security-Policy can forbid inline scripts.
try {
  var t = localStorage.getItem('tessel.theme')
  if (t !== 'dark' && t !== 'light') t = matchMedia('(prefers-color-scheme: light)').matches ? 'light' : 'dark'
  document.documentElement.dataset.theme = t
} catch (e) {}

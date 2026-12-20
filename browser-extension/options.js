const input = document.querySelector('#api');
chrome.storage.local.get({ api: 'http://127.0.0.1:8000/api/v1' }, (v) => { input.value = v.api; });
document.querySelector('#save').addEventListener('click', () => {
  chrome.storage.local.set({ api: input.value.replace(/\/$/, '') });
});

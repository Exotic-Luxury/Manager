// tab-utils.js - Utility functions for tab-related operations

/**
 * Parses a tab title to extract business name and screen name
 * @param {string} title - The full tab title
 * @returns {Object} Object with businessName and screenName properties
 */
function parseTabTitle(title) {
  const fullTitle = title || 'New Tab';
  let businessName = '';
  let screenName = fullTitle;
  
  // Split title by pipe character
  if (fullTitle.includes('|')) {
    const parts = fullTitle.split('|').map(p => p.trim());
    if (parts.length >= 2) {
      businessName = parts[0];
      screenName = parts.slice(1).join(' | '); // Join remaining parts in case there are multiple pipes
    }
  }
  
  return {
    businessName,
    screenName,
    fullTitle
  };
}

function webUrl(value) {
  if (typeof value !== 'string') return null;
  const url = URL.parse(value);
  if (!url || !['http:', 'https:'].includes(url.protocol) || url.username || url.password) return null;
  return url;
}

function isAppUrl(value, port) {
  return webUrl(value)?.origin === new URL(`http://127.0.0.1:${port}`).origin;
}

module.exports = {
  parseTabTitle,
  isAppUrl,
  webUrl
};
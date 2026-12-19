const { sanitizeSlug } = require('../server/sanitize');

const config = {
  port: 3066,
  serverTimeout: 120000,
  urls: {
    cdn: process.env.PARLASITE_CDN_URL || 'http://localhost:8080',
    cards: process.env.PARLASITE_CARDS_URL || 'http://localhost:3000',
    parladata: process.env.PARLASITE_DATA_URL || 'http://localhost:8000/v3',
    metaImages: process.env.PARLASITE_METAIMAGES_URL,
  },
  councilMandates: [
    {
      id: process.env.PARLASITE_MANDATE_ID,
      name: process.env.PARLASITE_CURRENT_MANDATE_NAME || '2026–2030',
    },
    ...JSON.parse(process.env.PARLASITE_ARCHIVED_COUNCIL_TERMS || '[]'),
  ],
  locale: 'sl-obcina-komen',
  leaderId: process.env.PARLASITE_LEADER_ID,
  rootOrgId: process.env.PARLASITE_ROOT_ORG_ID,
  mandateId: process.env.PARLASITE_MANDATE_ID,
  defaultCardDate: process.env.PARLASITE_DEFAULT_CARD_DATE,
  newsletterSegmentId: process.env.PARLASITE_NEWSLETTER_SEGMENT_ID,
};

config.locale = sanitizeSlug(config.locale);

const requiredIds = [
  'PARLASITE_LEADER_ID',
  'PARLASITE_ROOT_ORG_ID',
  'PARLASITE_MANDATE_ID',
];
const invalidIds = requiredIds.filter(
  (name) => !/^[1-9]\d*$/.test(process.env[name] || ''),
);
if (invalidIds.length) {
  throw new Error(
    `Set Parladata IDs (positive integers): ${invalidIds.join(', ')}`,
  );
}

module.exports = config;

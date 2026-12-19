const express = require('express');
const {
  asyncRender: ar,
  getOgImageUrl,
  getQueryParamString,
} = require('../utils');
const { i18n } = require('../server');
const { councilMandates, mandateId } = require('../../config');

const sm = i18n.siteMap;

const router = express.Router();

router.get(
  '/',
  ar((render, req, res, next) => {
    const term = req.query.mandat;
    if (term != null && typeof term !== 'string') return next();
    const requestedMandate =
      term == null
        ? null
        : councilMandates.find(
            ({ id, hasSessions }) => hasSessions && String(id) === term,
          );
    if (term != null && !requestedMandate) return next();
    const title = requestedMandate
      ? `${i18n('titles.session-list')} – ${requestedMandate.name}`
      : i18n('titles.session-list');
    render('seje', {
      ogImageUrl: getOgImageUrl('generic', {
        title,
      }),
      activeMenu: 'sessions',
      pageTitle: title,
      mandateId: requestedMandate ? requestedMandate.id : mandateId,
      ...(requestedMandate ? { archivedMandate: requestedMandate } : {}),
    });
  }),
);

router.get(
  `/${sm.sessions.search.base}`,
  ar((render, req) => {
    render('seje/isci', {
      activeMenu: 'sessions_search',
      pageTitle: i18n('titles.sessions-search'),
      query: getQueryParamString(req.query.q),
      mps: req.query.mps,
      pgs: req.query.pgs,
    });
  }),
);

module.exports = router;

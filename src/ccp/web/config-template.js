/* Chatbot shared configuration template primitives.
 * One visual/layout contract for QQ and WeChat; platform-specific cards are
 * composed by the page, not forked into a second stylesheet. */
(function () {
  'use strict';
  function e(v) {
    return (typeof window.esc === 'function') ? window.esc(v == null ? '' : v) : String(v == null ? '' : v);
  }
  function card(title, sub, body, opts) {
    opts = opts || {};
    var right = opts.right ? '<span class="right">' + opts.right + '</span>' : '';
    return '<section class="card' + (opts.style ? '" style="' + opts.style : '') + '">' +
      '<div class="card-head"><h3>' + e(title) + '</h3>' +
      (sub ? '<span class="sub">' + e(sub) + '</span>' : '') + right + '</div>' +
      '<div class="card-body">' + body + '</div></section>';
  }
  function field(label, control, hint) {
    return '<label class="cfg-field"><span>' + e(label) + '</span>' + control + '</label>' +
      (hint ? '<div class="cfg-note" style="margin-top:-4px;margin-bottom:8px">' + e(hint) + '</div>' : '');
  }
  function check(id, checked, label, badge) {
    return '<label class="checkline" style="margin-bottom:7px"><input type="checkbox" id="' + e(id) + '"' +
      (checked ? ' checked' : '') + '> ' + e(label) +
      (badge ? ' <span class="badge warn">' + e(badge) + '</span>' : '') + '</label>';
  }
  function note(text) {
    return '<div class="cfg-note">' + text + '</div>';
  }
  window.CCPConfigTemplate = { card: card, field: field, check: check, note: note, esc: e };
})();

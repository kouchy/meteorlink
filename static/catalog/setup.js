// The first installation of a Catalog (meteorlink/catalog/setup.py): the code printed on the machine, then one form.
// The server checks everything again; this page only asks and shows what it answers.
const $ = s => document.querySelector(s);
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));
const val = id => $('#' + id).value.trim();

async function post(path, body) {
  const r = await fetch('/' + path, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)});
  const j = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(j.error || 'error ' + r.status);
  return j;
}

$('#s_code').onsubmit = async e => {
  e.preventDefault();
  $('#codeErr').textContent = '';
  try {
    const m = await post('api/setup/check', {code: val('code')});
    $('#folder').textContent = m.folder;
    $('#user').textContent = m.user;
    $('#s_code').hidden = true;
    $('#s_form').hidden = false;
    $('#title').focus();
  } catch (err) { $('#codeErr').textContent = err.message; }
};
$('#acc').onchange = () => { $('#accBox').hidden = !$('#acc').checked; $('#rescue_admin').required = $('#header').required = $('#acc').checked; };

$('#s_form').onsubmit = async e => {
  e.preventDefault();
  $('#formErr').textContent = '';
  $('#go').disabled = true;
  const accounts = $('#acc').checked ? Object.fromEntries(['rescue_admin', 'header', 'ldap', 'groups_base', 'login_url', 'logout_url'].map(k => [k, val(k)])) : null;
  try {
    const m = await post('api/setup', {code: val('code'), title: val('title'), summary: val('summary'), url: val('url'),
      data_roots: $('#data_roots').value.split('\n').map(x => x.trim()).filter(Boolean), accounts});
    $('#s_form').hidden = true;
    $('#s_done').hidden = false;
    $('#next').innerHTML = m.accounts
      ? `<p>One thing is left on the machine: the front server has to send the login in <span class="mono">${esc(m.header)}</span>, and in
          <span class="mono">X-Catalog-Proxy</span> the secret kept in <span class="mono">${esc(m.secret_file)}</span>. An example for Apache is in the
          documentation, <a href="https://kouchy.github.io/meteorlink/users/catalog/accounts/" rel="noopener">Accounts</a>.</p>
         <p>Then sign in: <b>Administration → Add and remove</b> publishes your first dataset.</p>`
      : `<p>The site is read only. ${m.datasets ? '' : 'Describe your first dataset on the machine: '}<a href="https://kouchy.github.io/meteorlink/users/catalog/describe/" rel="noopener">Publish a dataset</a>.</p>`;
    wait(0);
  } catch (err) { $('#formErr').textContent = err.message; } finally { $('#go').disabled = false; }
};

// the site itself takes the place of this server: it answers /api/catalog
async function wait(n) {
  const ok = await fetch('/api/catalog').then(r => r.ok).catch(() => false);
  if (ok) { $('#open').hidden = false; $('#wait').hidden = true; return; }
  if (n > 40) { $('#wait').textContent = 'The site does not answer: read what it prints on the machine.'; return; }
  setTimeout(() => wait(n + 1), 500);
}

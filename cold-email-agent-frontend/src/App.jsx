import { useCallback, useEffect, useState } from 'react'

async function api(path, body) {
  const res = await fetch(path, body === undefined ? undefined : {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body),
  })
  const data = await res.json().catch(() => null)
  if (!res.ok) {
    const d = data?.detail
    throw new Error(typeof d === 'string' ? d : d ? JSON.stringify(d) : `Request failed (${res.status}). Is the backend running?`)
  }
  return data
}

const EMPTY = { email: '', company: '', role: '', recruiter_name: '', jd: '', post_url: '', source: 'manual' }
const csv = (s) => s.split(',').map((x) => x.trim()).filter(Boolean)

function Field({ label, area, value, onChange, ...rest }) {
  const Tag = area ? 'textarea' : 'input'
  return (
    <label>
      {label}
      <Tag value={value} onChange={(e) => onChange(e.target.value)} {...rest} />
    </label>
  )
}

export default function App() {
  const [status, setStatus] = useState(null)
  const [contacts, setContacts] = useState([])
  const [filter, setFilter] = useState('')
  const [tab, setTab] = useState('add')
  const [lead, setLead] = useState(EMPTY)
  const [leadSnapshot, setLeadSnapshot] = useState(null)
  const [post, setPost] = useState({ url: '', text: '' })
  const [query, setQuery] = useState({ roles: '', skills: '', locations: '', max_years: '', max_posts: '30' })
  const [search, setSearch] = useState({ running: false })
  const [drafts, setDrafts] = useState(null)
  const [draftMode, setDraftMode] = useState('draft_for_review')
  const [leadRecords, setLeadRecords] = useState([])
  const [selectedRecord, setSelectedRecord] = useState(null)
  const [busy, setBusy] = useState('')
  const [note, setNote] = useState({ text: '', bad: false })

  const refresh = useCallback(async () => {
    try {
      const [s, c, records] = await Promise.all([
        api('/pipeline/status'),
        api(`/contacts?limit=500${filter ? `&status=${filter}` : ''}`),
        api('/leads/records?limit=30'),
      ])
      setStatus(s)
      setContacts(c)
      setLeadRecords(records)
    } catch (e) {
      setStatus(null)
      setNote({ text: e.message, bad: true })
    }
  }, [filter])

  useEffect(() => { refresh() }, [refresh])
  useEffect(() => { api('/leads/search/status').then(setSearch).catch(() => {}) }, [])
  useEffect(() => {
    if (!search.running) return
    const id = setInterval(async () => {
      try {
        const s = await api('/leads/search/status')
        setSearch(s)
        if (!s.running) refresh()
      } catch { /* try again on the next tick */ }
    }, 4000)
    return () => clearInterval(id)
  }, [search.running, refresh])

  async function run(name, fn) {
    setBusy(name)
    setNote({ text: '', bad: false })
    try {
      const text = await fn()
      if (text) setNote({ text, bad: false })
    } catch (e) {
      setNote({ text: e.message, bad: true })
    } finally {
      setBusy('')
    }
  }

  const set = (setter) => (key) => (value) => setter((o) => ({ ...o, [key]: value }))
  const setL = set(setLead), setP = set(setPost), setQ = set(setQuery)

  const extract = () => run('extract', async () => {
    const r = await api('/leads/extract', post)
    setLeadSnapshot(r)
    setLead({
      email: r.emails[0] || '', company: r.company, role: r.matched_role,
      recruiter_name: r.recruiter_name, jd: r.jd, post_url: r.post_url, source: r.source,
    })
    return r.warnings.length
      ? `Lead record ${r.post_id} stored. Check before saving: ${r.warnings.join('; ')}`
      : `Lead record ${r.post_id} stored. Check the fields, then save the contact.`
  })

  const save = () => run('save', async () => {
    const r = await api('/leads/save', { ...lead, lead_snapshot: leadSnapshot })
    if (r.status === 'saved') {
      setLead(EMPTY); setLeadSnapshot(null); setPost({ url: '', text: '' }); await refresh()
    }
    return {
      saved: `Contact ${r.contact_id} saved. Full post details remain in lead record ${r.lead_record_id}.`,
      duplicate: `Contact already exists. Source is preserved in lead record ${r.lead_record_id}.`,
      review: `Lead record ${r.lead_record_id} saved for review; it needs a valid email, company, and role before it can enter contacts.`,
    }[r.status]
  })

  const startSearch = () => run('search', async () => {
    await api('/leads/search', {
      roles: csv(query.roles), skills: csv(query.skills), locations: csv(query.locations),
      max_years: query.max_years === '' ? null : Number(query.max_years),
      max_posts: Number(query.max_posts) || 30,
    })
    setSearch({ running: true })
  })

  const importExcel = () => run('import', async () => {
    const r = await api('/leads/import-excel', {})
    await refresh()
    return `Imported ${r.inserted}, skipped ${r.skipped_duplicates} duplicates, ${r.invalid.length} invalid rows${r.invalid.length ? `: ${r.invalid.join(', ')}` : ''}.`
  })

  const showDrafts = (c) => run('drafts', async () => {
    setDrafts({ contact: c, list: await api(`/contacts/${c.id}/drafts`) })
  })

  const showLeadRecord = (id) => run(`lead${id}`, async () => {
    setSelectedRecord(await api(`/leads/records/${id}`))
    return `Loaded full lead record ${id}.`
  })

  const draft = (c) => run(`draft${c.id}`, async () => {
      const r = await api(`/pipeline/run-once?contact_id=${c.id}&mode=${draftMode}`, {})
      await refresh()
      const current = await api(`/contacts/${c.id}`)
      setDrafts({ contact: current, list: await api(`/contacts/${c.id}/drafts`) })
      return r.status === 'drafted'
        ? `Email prepared for ${c.email} (${draftMode.replaceAll('_', ' ')}). Review it below.`
        : `Pipeline result: ${JSON.stringify(r)}`
  })

  const sendDraft = (c, d) => run(`send${d.id}`, async () => {
    if (!window.confirm(`Send the saved email to ${c.email} now? This sends a real email.`)) return 'Cancelled.'
    const r = await api(`/pipeline/drafts/${d.id}/send`, {})
    await refresh()
    const current = await api(`/contacts/${c.id}`)
    setDrafts({ contact: current, list: await api(`/contacts/${c.id}/drafts`) })
    return `Email sent to ${c.email}. Thread: ${r.thread_id || 'saved in Gmail'}.`
  })

  const authorizeGmail = () => run('gmail', async () => {
    const r = await api('/pipeline/gmail/authorize', {})
    await refresh()
    return r.message
  })

  const reset = (c) => run('reset', async () => {
    await api(`/contacts/${c.id}/reset`, {})
    await refresh()
    return `${c.email} is pending again.`
  })

  return (
    <main>
      <header>
        <h1>Cold Email Agent</h1>
        <p className="mode">
          {status
            ? `Default: ${status.send_mode.replaceAll('_', ' ')}. ${status.drafts_today} of ${status.daily_cap} emails today. Scheduler ${status.scheduler_running ? 'on' : 'off'}.`
            : 'Backend not reachable'}
        </p>
        <button onClick={authorizeGmail} disabled={!!busy}>
          {status?.gmail_token_found ? 'Gmail authorized' : 'Authorize Gmail'}
        </button>
      </header>

      {note.text && <p role="status" className={note.bad ? 'note bad' : 'note'}>{note.text}</p>}

      <div className="layout">
        <section>
          <nav>
            <button className={tab === 'add' ? 'tab on' : 'tab'} onClick={() => setTab('add')}>Add a job</button>
            <button className={tab === 'search' ? 'tab on' : 'tab'} onClick={() => setTab('search')}>Search LinkedIn</button>
          </nav>

          {tab === 'add' ? (
            <>
              <p className="mode">Post text and visible author contact details are stored with the structured lead. Save the contact to make it available for email drafting.</p>
              <Field label="Post link" value={post.url} onChange={setP('url')} placeholder="https://www.linkedin.com/posts/…" />
              <Field label="Or paste the post text" area rows="4" value={post.text} onChange={setP('text')} />
              <button onClick={extract} disabled={!!busy || !(post.url.trim() || post.text.trim())}>
                {busy === 'extract' ? 'Reading post…' : 'Fill from post'}
              </button>
              <hr />
              <Field label="Email" type="email" value={lead.email} onChange={setL('email')} />
              <Field label="Company" value={lead.company} onChange={setL('company')} />
              <Field label="Role" value={lead.role} onChange={setL('role')} />
              <Field label="Recruiter name (optional)" value={lead.recruiter_name} onChange={setL('recruiter_name')} />
              <Field label="Job description" area rows="5" value={lead.jd} onChange={setL('jd')} />
              <button className="primary" onClick={save} disabled={!!busy}>Save contact</button>
            </>
          ) : (
            <>
              <p className="mode">Each candidate is opened as a single post. When the post has no email, the app checks the author’s visible LinkedIn Contact info panel.</p>
              <Field label="Roles, comma separated" value={query.roles} onChange={setQ('roles')} placeholder="Blank uses search.yaml" />
              <Field label="Extra skills" value={query.skills} onChange={setQ('skills')} />
              <Field label="Locations" value={query.locations} onChange={setQ('locations')} />
              <Field label="Maximum years of experience" type="number" min="0" max="30" value={query.max_years} onChange={setQ('max_years')} />
              <Field label="Maximum posts" type="number" min="1" max="100" value={query.max_posts} onChange={setQ('max_posts')} />
              <button className="primary" onClick={startSearch} disabled={!!busy || search.running}>
                {search.running ? 'Searching… keep Chrome open' : 'Start search'}
              </button>
              {search.error && <p className="note bad">{search.error}</p>}
              {search.result && <pre>{JSON.stringify(search.result, null, 2)}</pre>}
            </>
          )}
        </section>

        <div>
          <section>
            <div className="bar">
              <h2>Contacts</h2>
              <select value={filter} onChange={(e) => setFilter(e.target.value)} aria-label="Filter by status">
                <option value="">All</option>
                <option value="pending">Pending</option>
                <option value="drafted">Drafted</option>
                <option value="sent">Sent</option>
                <option value="failed">Failed</option>
              </select>
              <button onClick={importExcel} disabled={!!busy}>Import Excel</button>
              <button onClick={refresh}>Refresh</button>
            </div>
            <label>
              New email mode
              <select value={draftMode} onChange={(e) => setDraftMode(e.target.value)}>
                <option value="dry_run">Dry run to local file</option>
                <option value="draft_for_review">Create Gmail draft</option>
              </select>
            </label>
            {contacts.length === 0 && <p className="empty">No contacts here. Add a job or import your Excel sheet.</p>}
            <ul>
              {contacts.map((c) => (
                <li key={c.id}>
                  <div className="who">
                    <strong>{c.company}</strong> <span className={`badge ${c.status}`}>{c.status}</span>
                    <div>{c.role}</div>
                    <small>{c.email}</small>
                    {c.error && <small className="err">{c.error}</small>}
                  </div>
                  {c.status === 'pending' && (
                    <button className="primary" onClick={() => draft(c)} disabled={!!busy}>
                      {busy === `draft${c.id}` ? 'Writing…' : 'Create email'}
                    </button>
                  )}
                  {['drafted', 'failed'].includes(c.status) && (
                    <button onClick={() => reset(c)} disabled={!!busy}>Reset</button>
                  )}
                  <button onClick={() => showDrafts(c)} disabled={!!busy}>View</button>
                </li>
              ))}
            </ul>
          </section>

          {drafts && (
            <section className="letter">
              <div className="bar">
                <h2>Drafts for {drafts.contact.email}</h2>
                <button onClick={() => setDrafts(null)}>Close</button>
              </div>
              {drafts.list.length === 0 && <p className="empty">No drafts yet.</p>}
              {drafts.list.map((d) => (
                <article key={d.id}>
                  <h3>{d.subject}</h3>
                  <small>{d.mode} via {d.llm_provider || 'unknown model'}, {new Date(d.created_at).toLocaleString()}</small>
                  {d.warnings?.length > 0 && <p className="note bad">{d.warnings.join('; ')}</p>}
                  <div className="body">{d.body}</div>
                  {drafts.contact.status === 'drafted' && d.mode !== 'send' && (
                    <button className="primary" onClick={() => sendDraft(drafts.contact, d)} disabled={!!busy}>
                      {busy === `send${d.id}` ? 'Sending…' : 'Send this email'}
                    </button>
                  )}
                </article>
              ))}
            </section>
          )}

          <section>
            <div className="bar"><h2>Stored lead records</h2><button onClick={refresh} disabled={!!busy}>Refresh</button></div>
            {leadRecords.length === 0 && <p className="empty">No lead records yet.</p>}
            <ul>
              {leadRecords.map((r) => (
                <li key={r.id}>
                  <div className="who">
                    <strong>{r.company || 'Company unknown'}</strong> <span className={`badge ${r.status}`}>{r.status}</span>
                    <div>{r.matched_role || 'Role unknown'}</div>
                    <small>{r.emails?.join(', ') || 'No email found'} · {r.author_name || r.source}</small>
                    {r.skip_reason && <small>{r.skip_reason}</small>}
                  </div>
                  <button onClick={() => showLeadRecord(r.id)} disabled={!!busy}>Details</button>
                </li>
              ))}
            </ul>
            {selectedRecord && <pre>{JSON.stringify(selectedRecord, null, 2)}</pre>}
          </section>
        </div>
      </div>
    </main>
  )
}

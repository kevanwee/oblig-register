const recorded = {
  none: {
    expiry: '2027-06-30', notice: '2027-04-01', escalation: '2027-03-18', reports: 6, days: 90
  },
  extend: {
    expiry: '2027-12-31', notice: '2027-10-02', escalation: '2027-09-18', reports: 12, days: 90,
    checks: { notice: '2027-10-01', escalation: '2027-09-17' }
  },
  shorten: {
    expiry: '2027-06-30', notice: '2027-05-01', escalation: '2027-04-17', reports: 6, days: 60,
    checks: { notice: '2027-04-30', escalation: '2027-04-16' }
  },
  both: {
    expiry: '2027-12-31', notice: '2027-11-01', escalation: '2027-10-18', reports: 12, days: 60
  }
}
const buttons = document.querySelectorAll('.sentences button')
const days = [...document.querySelectorAll('.days i')]
const weekend = document.getElementById('weekend')
const MARKS = ['escalation', 'notice', 'expiry']
const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec']

const label = iso => `${Number(iso.slice(8))} ${MONTHS[Number(iso.slice(5, 7)) - 1]}`

const checkLine = (state, mark) => state.checks
  ? `check: ${state[mark]} is a Saturday, and a notice given then may count as received on the next Business Day, which is too late. Act by ${state.checks[mark]}, or earlier if that is a public holiday\n`
  : ''

const trace = state => `renewal-notice
anchor expiry: ${state.expiry}
- ${state.days} calendar day(s) = ${state.notice}
${checkLine(state, 'notice')}  => ${state.notice}

escalation
anchor deadline of renewal-notice: ${state.notice}
- 14 calendar day(s) = ${state.escalation}
${checkLine(state, 'escalation')}  => ${state.escalation}

report
monthly from 2027-01-01 until ${state.expiry}: ${state.reports} occurrence(s)
  => 2027-01-01`

const draw = () => {
  const applied = [...buttons].filter(button => button.getAttribute('aria-pressed') === 'true')
  const name = applied.length === 2 ? 'both' : applied[0]?.dataset.change ?? 'none'
  const state = recorded[name]
  for (const day of days) {
    const iso = day.dataset.day
    const isReport = iso.endsWith('-01') && iso <= state.expiry
    const wasMarked = MARKS.some(mark => recorded.none[mark] === iso && state[mark] !== iso)
    day.className = [
      ...MARKS.filter(mark => state[mark] === iso),
      isReport && 'report',
      wasMarked && !isReport && 'was',
      iso > state.expiry && 'after'
    ].filter(Boolean).join(' ')
  }
  for (const mark of MARKS) {
    const cell = document.querySelector(`[data-cell=${mark}]`)
    cell.textContent = label(state[mark])
    cell.classList.toggle('same', state[mark] === recorded.none[mark])
  }
  const reports = document.querySelector('[data-cell=report]')
  reports.textContent = `${state.reports} reports`
  reports.classList.toggle('same', state.reports === recorded.none.reports)
  weekend.hidden = !state.checks
  if (state.checks) {
    weekend.textContent = `${label(state.notice)} and ${label(state.escalation)} are Saturdays. The tool says to act by ${label(state.checks.notice)} and ${label(state.checks.escalation)}, or earlier if those are public holidays.`
  }
  document.getElementById('trace').textContent = trace(state)
}

for (const button of buttons) {
  button.disabled = false
  button.addEventListener('click', () => {
    button.setAttribute('aria-pressed', String(button.getAttribute('aria-pressed') !== 'true'))
    draw()
  })
}

for (const button of document.querySelectorAll('.copy')) {
  button.addEventListener('click', async () => {
    const code = document.getElementById(button.dataset.copy)
    try {
      await navigator.clipboard.writeText(code.textContent)
      button.textContent = 'Copied'
    } catch {
      getSelection().selectAllChildren(code)
      button.textContent = 'Selected'
    }
    setTimeout(() => { button.textContent = 'Copy' }, 2000)
  })
  button.hidden = false
}

document.getElementById('hint').hidden = false
draw()

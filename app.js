const icons = {
  home: '<path d="m3 10 9-7 9 7v9a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/><path d="M9 21v-8h6v8"/>',
  check: '<rect x="4" y="4" width="16" height="16" rx="4"/><path d="m8 12 2.5 2.5L16 9"/>',
  message: '<path d="M21 15a4 4 0 0 1-4 4H8l-5 3V7a4 4 0 0 1 4-4h10a4 4 0 0 1 4 4z"/>',
  mail: '<rect x="3" y="5" width="18" height="14" rx="2"/><path d="m3 7 9 6 9-6"/>',
  calendar: '<rect x="3" y="5" width="18" height="16" rx="2"/><path d="M16 3v4M8 3v4M3 11h18"/>',
  sparkle: '<path d="m12 3 1.7 5.3L19 10l-5.3 1.7L12 17l-1.7-5.3L5 10l5.3-1.7zM19 16l.8 2.2L22 19l-2.2.8L19 22l-.8-2.2L16 19l2.2-.8z"/>',
  briefcase: '<rect x="3" y="7" width="18" height="13" rx="2"/><path d="M8 7V5a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2M3 12h18M10 12v2h4v-2"/>',
  search: '<circle cx="11" cy="11" r="7"/><path d="m20 20-4-4"/>',
  wand: '<path d="m15 4 5 5L8 21H3v-5zM13 6l5 5M5 3v4M3 5h4M19 15v6M16 18h6"/>',
  more: '<circle cx="5" cy="12" r="1"/><circle cx="12" cy="12" r="1"/><circle cx="19" cy="12" r="1"/>',
  bell: '<path d="M18 8a6 6 0 0 0-12 0c0 7-3 7-3 9h18c0-2-3-2-3-9M10 21h4"/>',
  menu: '<path d="M4 7h16M4 12h16M4 17h16"/>',
  plus: '<path d="M12 5v14M5 12h14"/>',
  sun: '<circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4"/>',
  paperclip: '<path d="m21 11.5-8.5 8.5a6 6 0 0 1-8.5-8.5l9-9a4 4 0 0 1 5.7 5.7l-9 9a2 2 0 0 1-2.9-2.9l8.5-8.5"/>',
  mic: '<rect x="9" y="2" width="6" height="12" rx="3"/><path d="M5 10a7 7 0 0 0 14 0M12 17v5M8 22h8"/>',
  'arrow-up': '<path d="m5 12 7-7 7 7M12 5v14"/>',
  listening: '<path d="M8 9V7a4 4 0 0 1 8 0v2M6 9h2v6H6a2 2 0 0 1-2-2v-2a2 2 0 0 1 2-2zM16 9h2a2 2 0 0 1 2 2v2a2 2 0 0 1-2 2h-2zM18 15c0 4-2 5-6 5"/>',
  video: '<rect x="3" y="5" width="13" height="14" rx="2"/><path d="m16 10 5-3v10l-5-3"/>',
  pin: '<path d="M20 10c0 5-8 12-8 12S4 15 4 10a8 8 0 1 1 16 0z"/><circle cx="12" cy="10" r="2.5"/>',
  focus: '<path d="M8 3H5a2 2 0 0 0-2 2v3M16 3h3a2 2 0 0 1 2 2v3M21 16v3a2 2 0 0 1-2 2h-3M8 21H5a2 2 0 0 1-2-2v-3"/><circle cx="12" cy="12" r="3"/>'
};

function hydrateIcons(root = document) {
  root.querySelectorAll('[data-icon]').forEach((element) => {
    const name = element.dataset.icon;
    if (icons[name]) element.innerHTML = `<svg viewBox="0 0 24 24" aria-hidden="true">${icons[name]}</svg>`;
  });
}

const pageData = {
  tasks: {
    icon: 'check', title: 'Tasks', subtitle: 'A clear place for everything that needs doing.',
    hero: 'Your priorities, thoughtfully organized.', copy: 'Winsotn keeps the important work moving, quietly handling dependencies, reminders, and next steps.',
    stats: [['Open', '6', '2 due today'], ['In progress', '3', 'Making good progress'], ['Completed', '24', 'This month']],
    rows: [['Send revised brand proposal', 'Client work · Due today', 'High'], ['Prepare interview questions', 'Hiring · Tomorrow', 'Medium'], ['Review Q4 team goals', 'Leadership · Due today', 'High']]
  },
  messages: {
    icon: 'message', title: 'Messages', subtitle: 'Every conversation, without the noise.',
    hero: 'Stay connected, stay focused.', copy: 'A unified home for important messages, with summaries and drafted responses ready when you need them.',
    stats: [['Unread', '3', 'Across 2 conversations'], ['Mentions', '2', 'Both answered'], ['Draft replies', '2', 'Ready for review']],
    rows: [['Design team', 'Maya: The latest prototype is ready to review', '9:34'], ['Project Atlas', 'Leo: I added the research notes below', '8:15'], ['Friday supper club', 'Oliver: Same place, same time?', 'Tue']]
  },
  mail: {
    icon: 'mail', title: 'Email', subtitle: 'A calmer inbox with the important work surfaced.',
    hero: 'Good communication, with less effort.', copy: 'Winsotn groups your mail, flags what matters, and prepares thoughtful replies in your voice.',
    stats: [['Needs a response', '4', '1 marked urgent'], ['For your review', '7', 'Summaries ready'], ['Archived today', '12', 'Handled with care']],
    rows: [['Alex Lin · Re: The proposal looks great', 'Can we schedule a quick call to walk through it?', '9:42'], ['Helena Moore · Design research notes', 'I’ve attached the findings from our latest sessions.', '8:16'], ['Quarterly · December edition', 'Ideas, updates, and projects worth following.', 'Yesterday']]
  },
  calendar: {
    icon: 'calendar', title: 'Calendar', subtitle: 'Protect time for what matters.',
    hero: 'Your day has room to breathe.', copy: 'Plan meetings, reserve focus time, and let Winsotn prepare the context before you arrive.',
    stats: [['Today', '3', 'Events planned'], ['Focus time', '90m', 'Protected this morning'], ['Open space', '2.5h', 'Available after lunch']],
    rows: [['10:00 · Product design sync', 'Design room · 4 guests', 'In 25 min'], ['11:30 · Focus time', 'Project proposal · 90 minutes', 'Protected'], ['14:00 · Lunch with Maya', 'The Greenhouse', 'Confirmed']]
  },
  memory: {
    icon: 'sparkle', title: 'Memory', subtitle: 'Context that grows with you.',
    hero: 'The useful details, remembered.', copy: 'Winsotn connects preferences, people, projects, and decisions so every answer feels more relevant.',
    stats: [['Memories', '128', 'Across 6 topics'], ['Connections', '46', 'People and projects'], ['Added this week', '9', 'All reviewable']],
    rows: [['Work preferences', 'Craige prefers concise updates before 9am', 'Last used today'], ['Important people', 'Maya leads product design at Northstar', 'Connected'], ['Active projects', 'Project Atlas · Discovery phase', 'Updated Monday']]
  },
  jobs: {
    icon: 'briefcase', title: 'Jobs', subtitle: 'Delegate the work and follow its progress.',
    hero: 'Working quietly in the background.', copy: 'Set a job in motion, review its plan, and let Winsotn report back when there is something meaningful to see.',
    stats: [['Running', '2', 'No attention needed'], ['Scheduled', '3', 'Starting this week'], ['Completed', '17', 'In your review queue']],
    rows: [['Research competitor launches', 'Scanning 18 trusted sources', 'Running'], ['Prepare weekly project digest', 'Scheduled for Friday, 8:00', 'Scheduled'], ['Organize travel confirmations', '12 documents categorized', 'Complete']]
  },
  research: {
    icon: 'search', title: 'Research', subtitle: 'Find the signal. Follow the evidence.',
    hero: 'From question to considered answer.', copy: 'Start a research thread, collect trusted sources, and ask Winsotn to synthesize what matters.',
    stats: [['Research threads', '8', '4 currently active'], ['Sources saved', '62', 'Across all projects'], ['Briefings', '5', 'Ready to read']],
    rows: [['AI assistant market landscape', '14 sources · Started yesterday', 'Active'], ['Sustainable materials for packaging', '8 sources · Brief ready', 'Ready'], ['Hybrid work trends for 2026', '6 sources · Added today', 'Collecting']]
  },
  create: {
    icon: 'wand', title: 'Create', subtitle: 'Turn a clear thought into something tangible.',
    hero: 'A considered first draft, on demand.', copy: 'Create briefs, emails, plans, presentations, and polished working documents with your context already in place.',
    stats: [['Drafts', '11', 'In your workspace'], ['Templates', '24', 'Curated for you'], ['Published', '6', 'This month']],
    rows: [['Project Atlas kickoff brief', 'Document · Last edited today', 'Draft'], ['December partner update', 'Email · 760 words', 'Review'], ['Northstar pitch outline', 'Presentation · 12 slides', 'Ready']]
  }
};

function renderStagedPage(page) {
  const data = pageData[page];
  const target = document.querySelector(`[data-view="${page}"]`);
  if (!data || !target || target.dataset.rendered) return;
  target.innerHTML = `
    <div class="stage-header">
      <div><p class="eyebrow">WINSOTN WORKSPACE</p><h1>${data.title}</h1><p>${data.subtitle}</p></div>
      <button class="button primary stage-new"><span class="icon" data-icon="plus"></span><span>New ${data.title.toLowerCase().replace(/s$/, '')}</span></button>
    </div>
    <section class="stage-hero">
      <span class="stage-icon"><span class="icon" data-icon="${data.icon}"></span></span>
      <div><h2>${data.hero}</h2><p>${data.copy}</p></div>
    </section>
    <div class="stage-grid">
      ${data.stats.map(([label, value, note]) => `<article class="stage-stat"><span>${label}</span><strong>${value}</strong><small>${note}</small></article>`).join('')}
    </div>
    <section class="stage-preview">
      <h3>${page === 'calendar' ? 'Coming up' : 'Recent ' + data.title.toLowerCase()}</h3>
      ${data.rows.map((row) => `<div class="preview-row"><span class="preview-dot"></span><div><strong>${row[0]}</strong><small>${row[1]}</small></div><span>${row[2]}</span></div>`).join('')}
    </section>`;
  target.dataset.rendered = 'true';
  hydrateIcons(target);
  target.querySelector('.stage-new').addEventListener('click', () => toast(`A new ${page} item is ready to be created.`));
}

function showPage(page) {
  if (page === 'overview' || pageData[page]) {
    renderStagedPage(page);
    document.querySelectorAll('.page-view').forEach((view) => view.classList.toggle('active', view.dataset.view === page));
    document.querySelectorAll('.nav-item').forEach((item) => item.classList.toggle('active', item.dataset.page === page));
    document.getElementById('currentCrumb').textContent = page === 'overview' ? 'Overview' : pageData[page].title;
    document.getElementById('sidebar').classList.remove('open');
    document.dispatchEvent(new CustomEvent('winston:page', { detail: { page } }));
    window.scrollTo({ top: 0, behavior: 'smooth' });
  }
}

function updateClock() {
  const now = new Date();
  const hour = now.getHours();
  const period = hour < 5 ? 'night' : hour < 12 ? 'morning' : hour < 17 ? 'afternoon' : hour < 22 ? 'evening' : 'night';
  document.getElementById('greetingHeading').textContent = `Good ${period}, Craige.`;
  document.getElementById('briefLabel').textContent = `${period[0].toUpperCase()}${period.slice(1)} brief`;
  document.getElementById('dateHeading').textContent = new Intl.DateTimeFormat('en-US', {
    weekday: 'long',
    month: 'long',
    day: 'numeric'
  }).format(now).toUpperCase();
}

let toastTimer;
function toast(message) {
  const node = document.getElementById('toast');
  node.textContent = message;
  node.classList.add('show');
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => node.classList.remove('show'), 3000);
}

document.addEventListener('click', (event) => {
  const pageLink = event.target.closest('[data-page]');
  if (pageLink) {
    event.preventDefault();
    showPage(pageLink.dataset.page);
  }
});

document.getElementById('newButton').addEventListener('click', () => showPage('tasks'));
document.getElementById('briefButton').addEventListener('click', () => {
  const period = document.getElementById('greetingHeading').textContent.match(/^Good (\w+),/)?.[1] || 'daily';
  toast(`Your ${period} brief is ready: 3 events, 6 tasks, and 4 emails need you.`);
});
document.getElementById('notificationButton').addEventListener('click', () => toast('You’re all caught up. Two background jobs are still running.'));
document.getElementById('menuButton').addEventListener('click', () => document.getElementById('sidebar').classList.toggle('open'));
document.querySelectorAll('.mail-row').forEach((row) => row.addEventListener('click', () => showPage('mail')));

const search = document.getElementById('globalSearch');
search.addEventListener('keydown', (event) => {
  if (event.key === 'Enter' && search.value.trim()) {
    const term = search.value.trim().toLowerCase();
    const match = Object.keys(pageData).find((page) => page.includes(term) || pageData[page].rows.some((row) => row.join(' ').toLowerCase().includes(term)));
    if (match) showPage(match);
    else toast(`No staged workspace found for “${search.value.trim()}”.`);
  }
});
document.addEventListener('keydown', (event) => {
  if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === 'k') {
    event.preventDefault();
    search.focus();
  }
});

hydrateIcons();
updateClock();
setInterval(updateClock, 60_000);

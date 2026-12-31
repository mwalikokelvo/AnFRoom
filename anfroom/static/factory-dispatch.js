/* Factory Dispatch — skill plans + story-Shorts packs, honestly.
   Dec 28, 2026 study, items 2-3: an "elite prompt" promising the
   fastest possible mastery, and a large automated-income claim
   from story Shorts assembled from footage pulled off the
   internet. Lessons kept, promises refused:
   - Skill plan: a deterministic 30-day practice structure with
     unconventional drills and a beginner-mistakes checklist.
     No top-1%, speed, or income guarantee — logged scores decide.
   - Story Shorts: your OWN or licensed footage only. Unlicensed
     pulled footage is refused here (copyright stays with the
     owner; reused content without original value is ineligible
     for monetization). Sound always, word-cued captions.
   - Nothing uploads or posts. Uploading is your tap, manual.
   - No network calls, no trackers; export is a local download. */
(function (root, factory) {
  'use strict';
  var api = factory();
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.FactoryDispatch = api;
})(typeof window !== 'undefined' ? window : null, function () {
  'use strict';
  var CLAIM = /(\$\s*[\d,]+|guarantee|top\s*1\s*%|as fast as humanly possible|passive income|made\s+\$|earn\s+\$)/i;
  var PULLED = /((pulled|downloaded|scraped|ripped|copied)\s+from|from\s+(the\s+)?(internet|youtube|tiktok|instagram|reels?)\b|https?:\/\/)/i;
  var DRILLS = [
    'Baseline drill: one representative task, timed, scored',
    'Slow-form reps of the weakest sub-skill from the baseline',
    'Worked-example rebuild from memory, then compare',
    'Error-hunt drill on yesterday\'s most repeated mistake',
    'Interleaved reps across two sub-skills',
    'Mini-project: one small finished piece end to end',
    'Review day: retest, log scores, plan the next week'];
  var TWISTS = [
    'Teach-back: explain today\'s drill aloud; every gap is tomorrow\'s first rep',
    'Constraint rep: remove one tool or step, then restore it',
    'Reverse-engineer one strong example, rebuild from memory, diff',
    'Produce the common beginner error on purpose, then drill the fix',
    'Closed-book retrieval of yesterday\'s pattern before new material',
    'Show the work to one real person; log where they get lost',
    'Interleave two sub-skills instead of blocking one'];
  var MISTAKES = [
    'Collecting tutorials instead of reps with feedback',
    'Practising only the easy parts you already like',
    'No baseline test, so progress is a feeling',
    'Copying a finished example without rebuilding from memory',
    'Long rare sessions instead of short daily reps',
    'Skipping review: the same error for weeks',
    'Comparing day-3 work to a year-3 highlight',
    'New tools before the current drill is stable'];

  function clean(s, max) {
    return String(s == null ? '' : s).replace(/\s+/g, ' ').trim().slice(0, max || 300);
  }
  function refuseClaims() {
    for (var i = 0; i < arguments.length; i++) {
      var m = CLAIM.exec(arguments[i] || '');
      if (m) throw new Error('Income/outcome claim refused ("' + m[0] +
        '"): unverified claims are never generated here.');
    }
  }
  function skillPlan(skill, level, minutes) {
    skill = clean(skill, 80);
    if (!skill) throw new Error('Name the skill first.');
    if (['beginner', 'some', 'intermediate', 'advanced'].indexOf(level) < 0)
      throw new Error('Pick a level.');
    minutes = Math.round(Number(minutes));
    if (!(minutes >= 10 && minutes <= 240))
      throw new Error('Minutes per day must be 10-240.');
    refuseClaims(skill);
    var warm = Math.max(2, Math.round(minutes * 0.15));
    var review = Math.max(2, Math.round(minutes * 0.15));
    var feedback = Math.max(2, Math.round(minutes * 0.20));
    var core = minutes - warm - review - feedback;
    if (core < 2) { warm = 2; feedback = 2; review = 2; core = minutes - 6; }
    var phases = [[1, 7, 'Foundation'], [8, 14, 'Volume reps'],
      [15, 21, 'Feedback and projects'], [22, 28, 'Pressure'],
      [29, 30, 'Test and review']];
    var days = [];
    for (var d = 1; d <= 30; d++) {
      var phase = phases.filter(function (p) { return d >= p[0] && d <= p[1]; })[0][2];
      var drill = DRILLS[(d - 1) % DRILLS.length];
      if (d === 1) drill = DRILLS[0] + ' (record the score; day 29 retests it)';
      if (d === 29) drill = 'Retest the exact day-1 baseline task, same scoring';
      if (d === 30) drill = 'Review scores; write the next 30 days from the evidence';
      days.push({ day: d, phase: phase, drill: drill + ' — applied to ' + skill,
        twist: TWISTS[(d - 1) % TWISTS.length],
        split: { warm: warm, core: core, feedback: feedback, review: review } });
    }
    var md = ['# 30-day practice plan: ' + skill, '',
      'Level: ' + level + ' · ' + minutes + ' min/day · ' + (minutes * 30) + ' minutes total',
      '', '> A practice structure, not magic: no top-1%, fastest-possible, or income guarantee.',
      '', '## Beginner mistakes to check weekly']
      .concat(MISTAKES.map(function (m) { return '- [ ] ' + m; }))
      .concat(['', '## Days'])
      .concat(days.map(function (x) {
        return '- Day ' + x.day + ' [' + x.phase + '] ' + x.drill +
          ' (' + x.split.warm + 'm retrieval / ' + x.split.core + 'm core / ' +
          x.split.feedback + 'm feedback / ' + x.split.review + 'm review). ' +
          'Unconventional: ' + x.twist;
      }))
      .concat(['', 'Doing the reps and getting real feedback are manual.'])
      .join('\n');
    return { skill: skill, level: level, minutes: minutes, days: days,
      mistakes: MISTAKES.slice(), markdown: md };
  }

  function storyPack(title, beats, footageLabel, sourceType, licenceNote,
                     originalValue, audioPlan) {
    title = clean(title, 120);
    originalValue = clean(originalValue, 300);
    audioPlan = clean(audioPlan, 200);
    beats = (beats || []).map(function (b) { return clean(b, 300); })
      .filter(function (b) { return b; });
    if (!title) throw new Error('Give the story a title.');
    if (beats.length < 3 || beats.length > 8)
      throw new Error('Story beats must be 3-8 lines.');
    if (originalValue.length < 20)
      throw new Error('Name your original story/commentary value (reused-content gate).');
    if (!audioPlan || /^(none|silent|silence|no\s+sound|muted?)$/i.test(audioPlan))
      throw new Error('Sound-always check failed: silent packs are rejected.');
    footageLabel = clean(footageLabel, 160);
    licenceNote = clean(licenceNote, 200);
    if (['own', 'licensed', 'public_domain'].indexOf(sourceType) < 0)
      throw new Error('Footage refused: only your own, licensed, or public-domain ' +
        'footage is packed. Unlicensed footage pulled from the internet is never ' +
        'packed here (copyright + reused-content risk).');
    if (PULLED.test(footageLabel) || PULLED.test(licenceNote))
      throw new Error('Footage refused: it describes material pulled from an online source.');
    if (sourceType !== 'own' && licenceNote.length < 8)
      throw new Error('Licensed/public-domain footage needs a licence note naming what you hold.');
    refuseClaims.apply(null, [title, originalValue].concat(beats));
    var hook = beats[0].split(' ').slice(0, 12).join(' ');
    var lines = [['hook', hook]].concat(beats.map(function (b, i) {
      return ['beat ' + (i + 1), b];
    }));
    var t = 0, shots = [], captions = [];
    lines.forEach(function (pair) {
      var words = pair[1].split(' ');
      var dur = Math.round(words.length / 2.5 * 10) / 10;
      shots.push({ at: Math.round(t * 10) / 10, label: pair[0], say: pair[1],
        show: footageLabel, source: sourceType, dur: dur });
      for (var j = 0; j < words.length; j += 4) {
        var chunk = words.slice(j, j + 4);
        var start = t + j / 2.5;
        captions.push({ start: Math.round(start * 100) / 100,
          end: Math.round((start + chunk.length / 2.5) * 100) / 100,
          text: chunk.join(' ') });
      }
      t += dur;
    });
    var md = ['# Story Short: ' + title, '',
      'Hook: ' + hook + ' · ~' + (Math.round(t * 10) / 10) + 's · sound: ' + audioPlan,
      'Original value: ' + originalValue, '', '## Shot list']
      .concat(shots.map(function (s) {
        return '- ' + s.at + 's [' + s.label + '] say: ' + s.say +
          ' | show: ' + s.show + ' (' + s.source + ')';
      }))
      .concat(['', '## Captions (word-cued)'])
      .concat(captions.map(function (c) {
        return '- ' + c.start + '–' + c.end + 's ' + c.text;
      }))
      .concat(['', 'Gate passed on declared sources only; verify licences you hold. ' +
        'Not a monetization guarantee.',
        'Filming, editing, voiceover, and uploading are manual, on your tap; ' +
        'nothing here uploads or posts.'])
      .join('\n');
    return { title: title, hook: hook, shots: shots, captions: captions,
      seconds: Math.round(t * 10) / 10, markdown: md };
  }

  function syntheticProof() {
    var plan = skillPlan('Spanish conversation', 'beginner', 45);
    var pack = storyPack('The morning the bus left without me',
      ['The bus pulled away as I reached the corner',
       'I walked the whole way and met an old friend',
       'We now walk together every single morning'],
      'my own phone clip of the street', 'own', '',
      'My own true story, told in my words, over my footage',
      'my voiceover plus street ambience');
    var refused = false;
    try {
      storyPack('A story title', ['one beat here', 'two beat here', 'three beat here'],
        'viral clip', 'unlicensed', '', 'a story I wrote myself in full', 'voiceover');
    } catch (e) { refused = true; }
    return { planDays: plan.days.length, storyShots: pack.shots.length,
      captionChunks: pack.captions.length, unlicensedRefused: refused };
  }

  function mount(doc) {
    doc = doc || document;
    if (doc.getElementById('factory-dispatch')) return null;
    function el(tag, text) {
      var e = doc.createElement(tag);
      if (text != null) e.textContent = text;
      return e;
    }
    function field(labelText, input) {
      var wrap = el('label', labelText + ' ');
      wrap.style.cssText = 'display:block;margin:6px 0';
      input.style.cssText = 'min-height:48px;min-width:48px;padding:10px;' +
        'border-radius:10px;width:100%;box-sizing:border-box';
      wrap.appendChild(input);
      return wrap;
    }
    function btn(text) {
      var b = el('button', text); b.type = 'button';
      b.setAttribute('aria-label', text);
      b.style.cssText = 'min-height:48px;min-width:48px;padding:10px 14px;' +
        'border-radius:10px;border:1px solid #c9a227;background:#0d2b1f;' +
        'color:#f5edd6;cursor:pointer;margin:4px';
      return b;
    }
    function download(name, text) {
      var blob = new Blob([text], { type: 'text/markdown' });
      var a = el('a'); a.href = URL.createObjectURL(blob); a.download = name;
      doc.body.appendChild(a); a.click(); a.remove();
      setTimeout(function () { URL.revokeObjectURL(a.href); }, 4000);
    }
    var box = el('section'); box.id = 'factory-dispatch';
    box.setAttribute('aria-label', 'Factory Dispatch');
    box.style.cssText = 'border:1px solid #c9a227;border-radius:14px;' +
      'padding:14px;margin:12px;background:#0d2b1f;color:#f5edd6';
    box.appendChild(el('h2', 'Factory Dispatch — skill plans, story Shorts'));
    box.appendChild(el('p',
      'Honest versions of two loud claims: a 30-day practice plan ' +
      '(no mastery or income guarantee — logged scores decide), and a ' +
      'story-Shorts pack from your own or licensed footage only. ' +
      'Unlicensed pulled footage is refused; sound always; ' +
      'uploading is your manual tap, never automated here.'));
    var status = el('p'); status.setAttribute('role', 'status');
    var out = el('pre');
    out.style.cssText = 'white-space:pre-wrap;max-height:420px;overflow:auto';
    var lastMd = '', lastName = 'factory-dispatch.md';
    function show(md, name, note) {
      lastMd = md; lastName = name; out.textContent = md;
      status.textContent = note;
    }
    function fail(e) { status.textContent = e.message; }

    box.appendChild(el('h3', '1 · Skill-mastery plan builder'));
    var skill = el('input'); skill.placeholder = 'Skill, e.g. Spanish conversation';
    skill.setAttribute('aria-label', 'Skill');
    var level = el('select'); level.setAttribute('aria-label', 'Current level');
    ['beginner', 'some', 'intermediate', 'advanced'].forEach(function (v) {
      var o = el('option', v); o.value = v; level.appendChild(o);
    });
    var minutes = el('input'); minutes.type = 'number';
    minutes.min = '10'; minutes.max = '240'; minutes.value = '45';
    minutes.setAttribute('aria-label', 'Minutes per day');
    var planBtn = btn('Build my 30-day plan');
    planBtn.addEventListener('click', function () {
      try {
        var p = skillPlan(skill.value, level.value, minutes.value);
        show(p.markdown, 'skill-plan.md',
          'Plan built: 30 days, ' + (p.minutes * 30) + ' minutes. ' +
          'A structure, not a guarantee.');
      } catch (e) { fail(e); }
    });
    [field('Skill', skill), field('Current level', level),
     field('Minutes per day', minutes), planBtn]
      .forEach(function (n) { box.appendChild(n); });

    box.appendChild(el('h3', '2 · Story-Shorts pipeline desk'));
    var title = el('input'); title.placeholder = 'Story title';
    title.setAttribute('aria-label', 'Story title');
    var beats = el('textarea'); beats.rows = 4;
    beats.placeholder = 'One story beat per line (3-8 lines), in your words';
    beats.setAttribute('aria-label', 'Story beats, one per line');
    var footage = el('input');
    footage.placeholder = 'Footage, e.g. my own phone clip of the street';
    footage.setAttribute('aria-label', 'Footage description');
    var source = el('select'); source.setAttribute('aria-label', 'Footage source');
    [['own', 'My own footage'], ['licensed', 'Licensed (I hold the licence)'],
     ['public_domain', 'Public domain'],
     ['unlicensed', 'Pulled from the internet / unlicensed']]
      .forEach(function (pair) {
        var o = el('option', pair[1]); o.value = pair[0]; source.appendChild(o);
      });
    var licence = el('input');
    licence.placeholder = 'Licence note (required if licensed/public domain)';
    licence.setAttribute('aria-label', 'Licence note');
    var value = el('input');
    value.placeholder = 'Your original story/commentary value';
    value.setAttribute('aria-label', 'Original value');
    var audio = el('input');
    audio.placeholder = 'Sound plan, e.g. my voiceover + street ambience';
    audio.setAttribute('aria-label', 'Sound plan');
    var storyBtn = btn('Build shot list + captions');
    storyBtn.addEventListener('click', function () {
      try {
        var p = storyPack(title.value, beats.value.split('\n'), footage.value,
          source.value, licence.value, value.value, audio.value);
        show(p.markdown, 'story-short.md',
          'Pack built: ' + p.shots.length + ' shots, ' + p.captions.length +
          ' caption chunks, ~' + p.seconds + 's. Upload stays your manual tap.');
      } catch (e) { fail(e); }
    });
    [field('Title', title), field('Story beats', beats),
     field('Footage', footage), field('Footage source', source),
     field('Licence note', licence), field('Original value', value),
     field('Sound plan (always)', audio), storyBtn]
      .forEach(function (n) { box.appendChild(n); });

    var dl = btn('Download markdown');
    dl.addEventListener('click', function () {
      if (!lastMd) { status.textContent = 'Build a plan or pack first.'; return; }
      download(lastName, lastMd);
      status.textContent = 'Download started — your file, on this device.';
    });
    box.appendChild(dl);
    box.appendChild(status);
    box.appendChild(out);
    var host = doc.getElementById('factory-dispatch-app');
    if (host) host.appendChild(box);
    else if (doc.body) doc.body.insertBefore(box, doc.body.firstChild);
    return box;
  }
  if (typeof document !== 'undefined') {
    if (document.readyState === 'loading')
      document.addEventListener('DOMContentLoaded', function () { mount(); });
    else mount();
  }
  return { skillPlan: skillPlan, storyPack: storyPack,
    syntheticProof: syntheticProof, mount: mount };
});

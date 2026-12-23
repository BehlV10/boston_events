r"""The home page's area buttons: click any mix of boroughs and neighborhoods on and off.

"All" turns every pick off, picking anything turns "All" off, and turning the last pick off brings "All" back. A
borough with none of its neighborhoods picked shows whole. activeSubarea holds the picked neighborhoods as one
string ("les_ev,astoria"), which is also what links (#city=manhattan,queens&sub=les_ev,astoria) and the saved area use.

Same file in nyc_events and boston_events. The page defines what differs: uxAllAreas(checked), uxSetAllAreas(),
uxLine() and uxClearLine() (Boston's subway lines).
"""

JS = r"""
    // ---- area_pick.py ----
    const uxHoodCity = Object.fromEntries(Object.entries(SUBAREAS_DATA).flatMap(([city, list]) => list.map(s => [s[0], city])));
    const uxHoodName = slug => (SUBAREAS_DATA[uxHoodCity[slug]].find(s => s[0] === slug) || [])[1];
    const uxCities = () => Array.from(cityBoxes).filter(b => b.checked).map(b => b.value);
    const uxHoods = () => activeSubarea && activeSubarea !== 'all' ? activeSubarea.split(',').filter(s => s in uxHoodCity) : [];
    const uxSetHoods = list => { activeSubarea = list.length ? list.join(',') : 'all'; };
    const uxNoArea = () => uxAllAreas(uxCities()) && !uxHoods().length;   // everywhere: "All" is on
    // Runs for every card, so what's picked is only worked out again when it changes
    let uxHoodKey = null, uxHoodSet = new Set(), uxHoodIn = new Set();
    function uxHoodOk(city, hood) {
      if (activeSubarea === 'all') return true;
      if (activeSubarea !== uxHoodKey) { uxHoodKey = activeSubarea; uxHoodSet = new Set(uxHoods()); uxHoodIn = new Set(uxHoods().map(s => uxHoodCity[s])); }
      return !uxHoodIn.has(city) || uxHoodSet.has(hood);
    }
    // A link can name neighborhoods without their borough
    function uxFixHoods(cityGiven) {
      const hoods = uxHoods();
      uxSetHoods(hoods);
      const at = new Set(hoods.map(s => uxHoodCity[s]));
      if (hoods.length) cityBoxes.forEach(b => { b.checked = at.has(b.value) || (cityGiven && b.checked); });
    }
    function uxAreaLabel() {
      if (uxLine()) return uxLine();
      if (uxNoArea()) return 'All areas';
      const hoods = uxHoods(), names = uxCities().flatMap(c => {
        const own = hoods.filter(s => uxHoodCity[s] === c);
        return own.length ? own.map(uxHoodName) : [CITY_LABELS_MAP[c]];
      });
      return names.length <= 2 ? names.join(' + ') : `${names.length} areas`;
    }
    function uxPickCity(city) {
      if (city === 'all') { uxSetAllAreas(); uxSetHoods([]); return; }
      const box = Array.from(cityBoxes).find(b => b.value === city);
      if (!box) return;
      if (uxNoArea()) cityBoxes.forEach(b => { b.checked = b === box; });
      else {
        box.checked = !box.checked;
        if (!box.checked) uxSetHoods(uxHoods().filter(s => uxHoodCity[s] !== city));
      }
      // Every borough on by hand, or none left, is the same as "All"
      const all = Array.from(locChips, c => c.dataset.city).filter(c => c !== 'all' && c !== 'other'), on = new Set(uxCities());
      if (!on.size || (!on.has('other') && !uxHoods().length && all.every(c => on.has(c)))) uxSetAllAreas();
    }
    function uxPickHood(city, hood) {
      const hoods = uxHoods();
      uxSetHoods(hood === 'all' ? hoods.filter(s => uxHoodCity[s] !== city) : hoods.includes(hood) ? hoods.filter(s => s !== hood) : [...hoods, hood]);
    }
    function uxLight(chip, on) {
      chip.classList.toggle('active', on);
      chip.setAttribute('aria-pressed', on ? 'true' : 'false');
    }
    function renderSubareaChips() {
      if (!subareaBar) return;
      const chips = new Set(Array.from(locChips, c => c.dataset.city)), everywhere = uxNoArea() || !!uxLine();
      const cities = everywhere ? [] : uxCities().filter(c => chips.has(c) && SUBAREAS_DATA[c]), key = cities.join(',') || null;
      if (key !== renderedSubareaCity || !key) {
        renderedSubareaCity = key;
        subareaBar.style.display = key ? 'flex' : 'none';
        subareaBar.innerHTML = cities.map((c, i) => (i ? '<span class="sub-break"></span>' : '')
          + `<button type="button" class="sub-chip" data-city="${c}" data-subarea="all"><span class="chip-icon">📍 </span>All ${CITY_LABELS_MAP[c] || c}</button>`
          + SUBAREAS_DATA[c].map(s => `<button type="button" class="sub-chip" data-city="${c}" data-subarea="${s[0]}">${s[2] || '📍'} ${s[1]}</button>`).join('')).join('');
      }
      const hoods = uxHoods();
      subareaBar.querySelectorAll('.sub-chip').forEach(b => uxLight(b, b.dataset.subarea === 'all' ? !hoods.some(s => uxHoodCity[s] === b.dataset.city) : hoods.includes(b.dataset.subarea)));
    }
    function updateLocChipsUI() {
      const on = uxCities(), all = uxNoArea();
      locChips.forEach(chip => uxLight(chip, !uxLine() && (chip.dataset.city === 'all' ? all : !all && on.includes(chip.dataset.city))));
      renderSubareaChips();
    }
    locChips.forEach(chip => chip.addEventListener('click', () => { uxClearLine(); uxPickCity(chip.dataset.city); apply(); }));
    if (subareaBar) subareaBar.addEventListener('click', e => {
      const chip = e.target.closest('.sub-chip');
      if (chip) { uxPickHood(chip.dataset.city, chip.dataset.subarea); apply(); }
    });
"""

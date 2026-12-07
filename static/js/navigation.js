/* Disclosure navigation: regular navigation links, not an ARIA menu widget. */
(() => {
    const header = document.querySelector('[data-cla-navigation]');
    if (!header) return;

    const toggle = header.querySelector('.cla-menu-toggle');
    const label = toggle?.querySelector('.cla-menu-toggle__label');
    const navigation = header.querySelector('#cla-primary-navigation');
    if (!toggle || !label || !navigation) return;

    const mobile = window.matchMedia('(max-width: 1280px)');
    const disclosures = [...header.querySelectorAll('.cla-submenu-toggle')];

    function setSubmenu(button, open) {
        button.setAttribute('aria-expanded', String(open));
        button.setAttribute('aria-label', `${open ? 'Close' : 'Open'} Our Work links`);
        button.closest('.nav-dropdown').classList.toggle('is-submenu-open', open);
    }

    function setMenu(open, restoreFocus = false) {
        header.classList.toggle('is-menu-open', open);
        toggle.setAttribute('aria-expanded', String(open));
        toggle.setAttribute('aria-label', open ? 'Close navigation' : 'Open navigation');
        label.textContent = open ? 'Close' : 'Menu';
        if (!open) disclosures.forEach(button => setSubmenu(button, false));
        if (restoreFocus) toggle.focus();
    }

    toggle.addEventListener('click', () => {
        if (mobile.matches) setMenu(!header.classList.contains('is-menu-open'));
    });

    disclosures.forEach(button => {
        button.addEventListener('click', () => {
            if (!mobile.matches) return;
            setSubmenu(button, button.getAttribute('aria-expanded') !== 'true');
        });
    });

    navigation.addEventListener('click', event => {
        if (mobile.matches && event.target.closest('a')) setMenu(false);
    });

    document.addEventListener('keydown', event => {
        if (event.key !== 'Escape' || !mobile.matches ||
            !header.classList.contains('is-menu-open')) return;

        const dropdown = event.target.closest?.('.nav-dropdown.is-submenu-open');
        if (dropdown) {
            const button = dropdown.querySelector('.cla-submenu-toggle');
            setSubmenu(button, false);
            button.focus();
        } else {
            setMenu(false, true);
        }
        event.preventDefault();
    });

    document.addEventListener('click', event => {
        if (mobile.matches && !header.contains(event.target)) setMenu(false);
    });

    document.addEventListener('focusin', event => {
        if (mobile.matches && !header.contains(event.target)) setMenu(false);
    });

    function resetLayout() {
        const focusWasInside = navigation.contains(document.activeElement);
        setMenu(false);
        if (mobile.matches && focusWasInside) toggle.focus();
    }

    if (mobile.addEventListener) mobile.addEventListener('change', resetLayout);
    else mobile.addListener(resetLayout);

    // Hide the mobile links only after working disclosure controls are ready.
    header.classList.add('is-enhanced');
    resetLayout();
})();

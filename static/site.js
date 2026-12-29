(() => {
  const toggle = document.querySelector('.menu-toggle');
  const nav = document.querySelector('.main-nav');

  if (toggle && nav) {
    toggle.addEventListener('click', () => {
      const open = nav.classList.toggle('open');
      toggle.setAttribute('aria-expanded', String(open));
      toggle.setAttribute('aria-label', open ? 'إغلاق القائمة' : 'فتح القائمة');
    });

    nav.querySelectorAll('a').forEach(link => link.addEventListener('click', () => {
      nav.classList.remove('open');
      toggle.setAttribute('aria-expanded', 'false');
      toggle.setAttribute('aria-label', 'فتح القائمة');
    }));
  }

  // Select the service the visitor clicked, then guide them to the inquiry form.
  const serviceSelect = document.querySelector('.contact-form select[name="service"]');
  document.querySelectorAll('.service-link[data-service]').forEach(link => {
    link.addEventListener('click', () => {
      const requestedService = link.getAttribute('data-service');
      if (!serviceSelect || !requestedService) return;
      const matchingOption = Array.from(serviceSelect.options).find(option => option.value === requestedService);
      if (matchingOption) serviceSelect.value = matchingOption.value;
    });
  });

  // Soft reveal for the premium sections without affecting keyboard or reduced-motion users.
  const reducedMotion = window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  if (!reducedMotion && 'IntersectionObserver' in window) {
    const revealTargets = document.querySelectorAll('.service-card, .process-card, .project-card, .about-frame');
    revealTargets.forEach(node => node.classList.add('reveal-ready'));
    const observer = new IntersectionObserver(entries => {
      entries.forEach(entry => {
        if (entry.isIntersecting) {
          entry.target.classList.add('reveal-visible');
          observer.unobserve(entry.target);
        }
      });
    }, { threshold: 0.12 });
    revealTargets.forEach(node => observer.observe(node));
  }
})();

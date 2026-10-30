document.addEventListener('DOMContentLoaded', () => {
  document.querySelectorAll('.alert').forEach((item) => {
    setTimeout(() => {
      item.classList.add('alert-hidden');
      setTimeout(() => item.remove(), 300);
    }, 5000);
  });

  const sidebar = document.querySelector('#main-sidebar');
  const toggle = document.querySelector('.menu-toggle');
  if (sidebar && toggle) {
    toggle.addEventListener('click', () => {
      const isOpen = sidebar.classList.toggle('is-open');
      toggle.setAttribute('aria-expanded', String(isOpen));
      document.body.classList.toggle('menu-open', isOpen);
    });
    document.addEventListener('click', (event) => {
      if (window.innerWidth <= 900 && sidebar.classList.contains('is-open') &&
          !sidebar.contains(event.target) && event.target !== toggle) {
        sidebar.classList.remove('is-open');
        toggle.setAttribute('aria-expanded', 'false');
        document.body.classList.remove('menu-open');
      }
    });
  }

  const teacherSearch = document.querySelector('#teacher-search');
  const teacherSelect = document.querySelector('#id_teacher');
  const teacherCount = document.querySelector('#teacher-count');
  if (teacherSearch && teacherSelect) {
    const filterTeachers = () => {
      const query = teacherSearch.value.trim().toLocaleLowerCase();
      let visible = 0;
      [...teacherSelect.options].forEach((option) => {
        const matches = !query || option.text.toLocaleLowerCase().includes(query);
        option.hidden = !matches;
        if (matches && option.value) visible += 1;
      });
      if (teacherCount) teacherCount.textContent = `${visible} دبیر فعال پیدا شد`;
      if (teacherSelect.selectedOptions[0]?.hidden) teacherSelect.value = '';
    };
    teacherSearch.addEventListener('input', filterTeachers);
    filterTeachers();
  }
});

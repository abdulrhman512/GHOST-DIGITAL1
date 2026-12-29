(() => {
  const templates = {
    serviceRows: () => `<div class="repeat-row service-row"><div class="repeat-row-title">خدمة جديدة</div><label>اسم الخدمة<input name="service_title[]" maxlength="90" placeholder="اسم الخدمة"></label><label>وصف الخدمة<textarea name="service_description[]" rows="2" maxlength="280" placeholder="وصف مختصر للخدمة"></textarea></label><button type="button" class="remove-row" aria-label="حذف الخدمة">×</button></div>`,
    projectRows: () => `<div class="repeat-row project-row"><div class="repeat-row-title">مشروع جديد</div><label>اسم المشروع<input name="project_title[]" maxlength="100" placeholder="اسم المشروع"></label><label>التصنيف<input name="project_category[]" maxlength="70" placeholder="موقع إلكتروني"></label><label>وصف مختصر<textarea name="project_description[]" rows="2" maxlength="260" placeholder="وصف المشروع"></textarea></label><label>رابط صورة المشروع<input name="project_image[]" placeholder="https://..."></label><button type="button" class="remove-row" aria-label="حذف المشروع">×</button></div>`,
    socialRows: () => `<div class="repeat-row social-row"><label>اسم المنصة<input name="social_name[]" placeholder="Instagram"></label><label>الرابط<input name="social_url[]" placeholder="https://..."></label><button type="button" class="remove-row" aria-label="حذف الرابط">×</button></div>`
  };
  document.querySelectorAll('[data-add]').forEach(button => button.addEventListener('click', () => {
    const target = document.getElementById(button.dataset.add);
    const create = templates[button.dataset.add];
    if (target && create) target.insertAdjacentHTML('beforeend', create());
  }));
  document.addEventListener('click', event => {
    const remove = event.target.closest('.remove-row');
    if (remove) remove.closest('.repeat-row')?.remove();
  });
})();

(() => {
  const serviceRows = document.getElementById('serviceRows');
  const faqRows = document.getElementById('faqRows');
  const templates = {
    serviceRows: () => `<article class="repeat-card service-edit"><div class="repeat-card-top"><b>خدمة جديدة</b><label class="toggle-label"><input type="checkbox" name="service_active[]" checked><span>منشورة للعملاء</span></label><button class="remove-card" type="button" aria-label="حذف الخدمة">×</button></div><div class="field-grid"><label>اسم الخدمة — عربي<input name="service_title_ar[]" required></label><label>Service name — English<input name="service_title_en[]"></label><label class="span-all">وصف الخدمة — عربي<textarea name="service_desc_ar[]" rows="2"></textarea></label><label class="span-all">Description — English<textarea name="service_desc_en[]" rows="2"></textarea></label><label>السعر المنشور<input name="service_price[]" placeholder="مثال: 99"></label><label>العملة العامة<input value="يتم تحديدها أعلى الصفحة" disabled></label><label>ملاحظة السعر — عربي<input name="service_note_ar[]" value="يحدد حسب المتطلبات"></label><label>Price note — English<input name="service_note_en[]" value="Quoted to scope"></label></div></article>`,
    projectRows: () => `<article class="repeat-card project-edit"><div class="repeat-card-top"><b>مشروع جديد</b><button class="remove-card" type="button" aria-label="حذف المشروع">×</button></div><div class="field-grid"><label>اسم المشروع<input name="project_title[]"></label><label>التصنيف<input name="project_category[]"></label><label class="span-all">وصف مختصر<textarea name="project_description[]" rows="2"></textarea></label><label class="span-all">رابط صورة المشروع<input name="project_image[]" placeholder="https://..."></label></div></article>`,
    faqRows: () => `<article class="repeat-card"><div class="repeat-card-top"><b>سؤال جديد</b><button class="remove-card" type="button" aria-label="حذف السؤال">×</button></div><div class="field-grid"><label>السؤال بالعربية<input name="faq_q_ar[]"></label><label>Question in English<input name="faq_q_en[]"></label><label>الإجابة بالعربية<textarea name="faq_a_ar[]" rows="2"></textarea></label><label>Answer in English<textarea name="faq_a_en[]" rows="2"></textarea></label></div></article>`
  };

  document.querySelectorAll('[data-add]').forEach(button => {
    button.addEventListener('click', () => {
      const target = document.getElementById(button.dataset.add);
      const template = templates[button.dataset.add];
      if (target && template) {
        target.insertAdjacentHTML('beforeend', template());
        target.lastElementChild?.scrollIntoView({behavior: 'smooth', block: 'nearest'});
      }
    });
  });

  document.addEventListener('click', event => {
    const remove = event.target.closest('.remove-card');
    if (remove) remove.closest('.repeat-card')?.remove();
  });

  const form = document.getElementById('adminEditor');
  if (form) {
    form.addEventListener('submit', () => {
      if (!serviceRows) return;
      serviceRows.querySelectorAll('.service-edit').forEach((card, index) => {
        const checkbox = card.querySelector('input[name="service_active[]"]');
        if (checkbox) checkbox.value = String(index);
      });
    });
  }
})();

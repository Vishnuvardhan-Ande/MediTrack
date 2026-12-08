(() => {
  const csrf = document.querySelector('meta[name="csrf-token"]')?.content || '';

  document.querySelectorAll('[data-auth-tab]').forEach((tab) => {
    tab.addEventListener('click', () => {
      const target = tab.dataset.authTab;
      document.querySelectorAll('[data-auth-tab]').forEach((button) => {
        const selected = button === tab;
        button.classList.toggle('is-active', selected);
        button.setAttribute('aria-selected', String(selected));
      });
      document.querySelectorAll('[data-auth-form]').forEach((form) => {
        form.classList.toggle('is-hidden', form.dataset.authForm !== target);
      });
    });
  });

  document.querySelectorAll('.flash-close').forEach((button) => {
    button.addEventListener('click', () => button.closest('.flash-message')?.remove());
  });

  document.querySelectorAll('[data-confirm-delete]').forEach((form) => {
    form.addEventListener('submit', (event) => {
      if (!window.confirm('Remove this medicine and its saved package image from your cabinet?')) event.preventDefault();
    });
  });

  const picker = document.querySelector('#medicine-images');
  const fileList = document.querySelector('#selected-files');
  const readButton = document.querySelector('#read-labels');
  const message = document.querySelector('#upload-message');
  const resultRegion = document.querySelector('#review-results');
  const refreshButton = document.querySelector('#refresh-cabinet');
  let selectedFiles = [];
  let savedCount = 0;

  function setMessage(text, kind = '') {
    if (!message) return;
    message.textContent = text;
    message.className = `upload-message${kind ? ` message-${kind}` : ''}`;
  }

  function clearChildren(element) {
    while (element?.firstChild) element.removeChild(element.firstChild);
  }

  if (picker && fileList && readButton && resultRegion) {
    picker.addEventListener('change', () => {
      selectedFiles = Array.from(picker.files || []);
      clearChildren(fileList);
      clearChildren(resultRegion);
      setMessage('');
      const errors = [];
      if (selectedFiles.length > 10) errors.push('Choose no more than 10 photos at a time.');
      selectedFiles.forEach((file) => {
        const extension = file.name.split('.').pop()?.toLowerCase();
        if (!['jpg', 'jpeg', 'png'].includes(extension)) errors.push(`${file.name}: choose a JPG, JPEG, or PNG image.`);
        if (file.size > 8 * 1024 * 1024) errors.push(`${file.name}: each photo must be 8 MB or smaller.`);
        const item = document.createElement('div');
        item.className = 'file-preview';
        const img = document.createElement('img');
        img.alt = `Preview of ${file.name}`;
        img.src = URL.createObjectURL(file);
        const name = document.createElement('span');
        name.textContent = file.name;
        const size = document.createElement('small');
        size.textContent = `${(file.size / 1024 / 1024).toFixed(1)} MB`;
        item.append(img, name, size);
        fileList.append(item);
      });
      readButton.disabled = selectedFiles.length === 0 || errors.length > 0;
      if (errors.length) setMessage(errors.join(' '), 'error');
      else if (selectedFiles.length) setMessage(`${selectedFiles.length} photo${selectedFiles.length === 1 ? '' : 's'} ready for review.`, 'success');
    });

    readButton.addEventListener('click', async () => {
      if (!selectedFiles.length) return;
      readButton.disabled = true;
      readButton.textContent = 'Sending images to Gemini…';
      setMessage('Gemini is reading the package images. This can take a moment.', 'info');
      clearChildren(resultRegion);
      const body = new FormData();
      selectedFiles.forEach((file) => body.append('files', file, file.name));
      try {
        const response = await fetch('/api/extract', {
          method: 'POST',
          headers: { 'X-CSRFToken': csrf, Accept: 'application/json' },
          body,
          credentials: 'same-origin',
        });
        const payload = await response.json();
        if (!response.ok) throw new Error(payload.error || 'The images could not be read. Please try again.');
        (payload.results || []).forEach(renderReviewCard);
        const errors = (payload.results || []).filter((item) => item.error).length;
        setMessage(errors ? `Gemini could not extract ${errors} photo${errors === 1 ? '' : 's'}. Enter those details manually; no information has been saved.` : 'Review every Gemini suggestion below. No medicine is saved until you confirm it.', errors ? 'info' : 'success');
      } catch (error) {
        setMessage(error.message || 'Could not reach Google Gemini. Refresh and try again.', 'error');
      } finally {
        readButton.disabled = selectedFiles.length === 0;
        readButton.innerHTML = 'Extract with AI <span aria-hidden="true">↗</span>';
      }
    });
  }

  function addField(container, { label, name, value, required = false, help = '' }) {
    const wrapper = document.createElement('div');
    wrapper.className = 'review-field';
    const labelEl = document.createElement('label');
    labelEl.textContent = label;
    const input = document.createElement('input');
    input.name = name;
    input.type = 'text';
    input.value = value || '';
    input.required = required;
    input.maxLength = name === 'name' ? 160 : name === 'batch_number' ? 80 : 24;
    input.autocomplete = 'off';
    input.placeholder = name.includes('date') ? 'YYYY-MM or YYYY-MM-DD' : 'Add the printed information';
    if (value && name !== 'expiry_date') input.readOnly = true;
    if (value && name === 'expiry_date') input.readOnly = true;
    const helpEl = document.createElement('small');
    helpEl.className = 'field-help';
    if (help) helpEl.textContent = help;
    else if (value) helpEl.textContent = 'AI-extracted suggestion · check it against the physical package.';
    else helpEl.textContent = name === 'expiry_date' ? 'Enter the expiry exactly as printed; month-only values remain month-only.' : 'No clear value was extracted. Enter it after checking the package.';
    wrapper.append(labelEl, input, helpEl);
    container.append(wrapper);
    return input;
  }

  function renderReviewCard(result) {
    const file = selectedFiles[result.index];
    if (!file) return;
    const fields = result.fields || {};
    const card = document.createElement('article');
    card.className = 'review-card';
    const header = document.createElement('div');
    header.className = 'review-card-header';
    const titleWrap = document.createElement('div');
    const kicker = document.createElement('span');
    kicker.className = 'section-kicker';
    kicker.textContent = `PACKAGE ${String(result.index + 1).padStart(2, '0')} · REVIEW REQUIRED`;
    const title = document.createElement('h3');
    title.textContent = file.name;
    titleWrap.append(kicker, title);
    const status = document.createElement('span');
    status.className = 'review-status';
    status.textContent = 'Not saved';
    header.append(titleWrap, status);

    const body = document.createElement('div');
    body.className = 'review-card-body';
    const photoWrap = document.createElement('div');
    photoWrap.className = 'review-photo-wrap';
    const photo = document.createElement('img');
    photo.src = URL.createObjectURL(file);
    photo.alt = `Original uploaded medicine package: ${file.name}`;
    photoWrap.append(photo);
    const photoCaption = document.createElement('span');
    photoCaption.className = 'photo-caption';
    photoCaption.textContent = 'ORIGINAL IMAGE · NOT YET SAVED';
    photoWrap.append(photoCaption);

    const form = document.createElement('form');
    form.className = 'review-form';
    const notice = document.createElement('div');
    notice.className = 'verification-banner';
    notice.textContent = 'Please verify whether the extracted medicine information and expiry date match the information printed on your physical medicine packaging.';
    form.append(notice);
    if (result.error || fields.quality_warning) {
      const extractionWarning = document.createElement('div');
      extractionWarning.className = 'notice notice-warning';
      extractionWarning.textContent = result.error || fields.quality_warning;
      form.append(extractionWarning);
    }
    const grid = document.createElement('div');
    grid.className = 'review-fields-grid';
    addField(grid, { label: 'Medicine name *', name: 'name', value: fields.medicine_name, required: true });
    addField(grid, { label: 'Expiry date *', name: 'expiry_date', value: fields.expiry_date, required: true });
    addField(grid, { label: 'Manufacturing date', name: 'manufacturing_date', value: fields.manufacturing_date });
    addField(grid, { label: 'Batch number', name: 'batch_number', value: fields.batch_number });
    form.append(grid);

    const verify = document.createElement('label');
    verify.className = 'verification-check';
    const checkbox = document.createElement('input');
    checkbox.type = 'checkbox';
    checkbox.name = 'verification_confirmed';
    checkbox.value = 'yes';
    checkbox.required = true;
    const checkText = document.createElement('span');
    checkText.textContent = 'I checked these details against the physical medicine packaging.';
    verify.append(checkbox, checkText);
    form.append(verify);

    const actions = document.createElement('div');
    actions.className = 'form-actions';
    const confirm = document.createElement('button');
    confirm.className = 'button button-primary';
    confirm.type = 'submit';
    confirm.textContent = 'Confirm and Save';
    const edit = document.createElement('button');
    edit.className = 'button button-secondary';
    edit.type = 'button';
    edit.textContent = 'Edit Information';
    edit.addEventListener('click', () => {
      form.querySelectorAll('input[type="text"]').forEach((input) => { input.readOnly = false; });
      form.querySelector('input[name="name"]')?.focus();
      edit.textContent = 'Information is editable';
      edit.classList.add('is-selected');
    });
    actions.append(confirm, edit);
    form.append(actions);
    body.append(photoWrap, form);
    card.append(header, body);
    resultRegion.append(card);

    form.addEventListener('submit', async (event) => {
      event.preventDefault();
      if (!form.reportValidity()) return;
      confirm.disabled = true;
      edit.disabled = true;
      confirm.textContent = 'Saving verified record…';
      const saveData = new FormData(form);
      saveData.append('image', file, file.name);
      try {
        const response = await fetch('/medicines', {
          method: 'POST',
          headers: { 'X-CSRFToken': csrf, Accept: 'application/json' },
          body: saveData,
          credentials: 'same-origin',
        });
        const payload = await response.json();
        if (!response.ok) throw new Error(payload.error || 'The verified record could not be saved.');
        form.remove();
        status.className = 'review-status review-saved';
        status.textContent = 'Verified and saved';
        const success = document.createElement('p');
        success.className = 'saved-message';
        success.textContent = `${payload.name} is now in your private cabinet.`;
        const link = document.createElement('a');
        link.className = 'text-link';
        link.href = payload.detail_url;
        link.textContent = 'View saved record →';
        body.append(success, link);
        card.classList.add('review-card-saved');
        savedCount += 1;
        if (refreshButton) refreshButton.classList.remove('is-hidden');
      } catch (error) {
        confirm.disabled = false;
        edit.disabled = false;
        confirm.textContent = 'Confirm and Save';
        setMessage(error.message || 'The record could not be saved. Please try again.', 'error');
      }
    });
  }

  refreshButton?.addEventListener('click', () => window.location.reload());
})();

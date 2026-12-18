(function () {
  const sidebar = document.getElementById('sidebar');
  const toggle = document.getElementById('menuToggle');
  const backdrop = document.getElementById('sidebarBackdrop');
  if (toggle && sidebar && backdrop) {
    const close = () => {
      sidebar.classList.remove('open');
      backdrop.classList.remove('open');
    };
    toggle.addEventListener('click', () => {
      sidebar.classList.toggle('open');
      backdrop.classList.toggle('open');
    });
    backdrop.addEventListener('click', close);
    document.addEventListener('keydown', (event) => {
      if (event.key === 'Escape') close();
    });
  }

  document.querySelectorAll('.form-field input[required], .form-field select[required], .form-field textarea[required]')
    .forEach((field) => {
      const label = field.closest('.form-field')?.querySelector('label');
      if (label && !label.classList.contains('required-label')) {
        label.classList.add('required-label');
      }
    });

  const searchInput = document.getElementById('globalSearchInput');
  const searchResults = document.getElementById('globalSearchResults');
  if (searchInput && searchResults) {
    let timer;
    let controller;
    const searchUrl = '/search/suggest/';
    const escapeHtml = (value) => String(value || '')
      .replaceAll('&', '&amp;')
      .replaceAll('<', '&lt;')
      .replaceAll('>', '&gt;')
      .replaceAll('"', '&quot;')
      .replaceAll("'", '&#039;');
    const renderEmpty = (text) => {
      searchResults.innerHTML = `<div class="global-search-empty">${text}</div>`;
      searchResults.hidden = false;
    };
    searchInput.addEventListener('input', () => {
      window.clearTimeout(timer);
      if (controller) controller.abort();
      const query = searchInput.value.trim();
      if (!query) {
        searchResults.hidden = true;
        searchResults.innerHTML = '';
        return;
      }
      timer = window.setTimeout(async () => {
        controller = new AbortController();
        try {
          const response = await fetch(`${searchUrl}?q=${encodeURIComponent(query)}`, {
            headers: { 'X-Requested-With': 'Fetch' },
            signal: controller.signal,
          });
          if (!response.ok) {
            renderEmpty('Поиск временно недоступен');
            return;
          }
          const data = await response.json();
          if (!data.results || data.results.length === 0) {
            renderEmpty('Ничего не найдено');
            return;
          }
          searchResults.innerHTML = data.results.map((item) => `
            <a class="global-search-result" href="${item.url}">
              <span>${escapeHtml(item.category_label)}</span>
              <strong>${escapeHtml(item.title)}</strong>
              <small>${escapeHtml(item.number || item.summary || '')}</small>
            </a>
          `).join('') + `
            <a class="global-search-all" href="/search/?q=${encodeURIComponent(query)}">
              Показать все результаты
            </a>
          `;
          searchResults.hidden = false;
        } catch (error) {
          if (error.name !== 'AbortError') renderEmpty('Поиск временно недоступен');
        }
      }, 300);
    });
    document.addEventListener('click', (event) => {
      if (!searchResults.contains(event.target) && event.target !== searchInput) {
        searchResults.hidden = true;
      }
    });
  }

  const chatPanel = document.getElementById('applicationChat');
  if (chatPanel) {
    const chatForm = document.getElementById('chatForm');
    const chatMessages = document.getElementById('chatMessages');
    const chatError = document.getElementById('chatError');
    const messagesUrl = chatPanel.dataset.messagesUrl;
    const sendUrl = chatPanel.dataset.sendUrl;
    let latestMessageId = 0;
    chatMessages.querySelectorAll('.chat-message').forEach((message) => {
      latestMessageId = Math.max(latestMessageId, Number(message.dataset.messageId || 0));
    });

    const appendMessage = (message) => {
      const empty = chatMessages.querySelector('.empty-state');
      if (empty) empty.remove();
      const article = document.createElement('article');
      article.className = `chat-message${message.is_mine ? ' mine' : ''}`;
      article.dataset.messageId = message.id;
      const author = document.createElement('strong');
      author.textContent = message.author;
      const time = document.createElement('time');
      time.textContent = message.created_at;
      article.append(author, time);
      if (message.text) {
        const text = document.createElement('p');
        text.textContent = message.text;
        article.append(text);
      }
      (message.attachments || []).forEach((attachment) => {
        if ((attachment.mime || '').startsWith('image/')) {
          const imageLink = document.createElement('a');
          imageLink.href = attachment.url;
          imageLink.target = '_blank';
          const image = document.createElement('img');
          image.className = 'chat-image-preview';
          image.src = attachment.url;
          image.alt = attachment.name;
          imageLink.append(image);
          article.append(imageLink);
          return;
        }
        if ((attachment.mime || '').startsWith('video/')) {
          const video = document.createElement('video');
          video.className = 'chat-video-preview';
          video.controls = true;
          video.preload = 'metadata';
          const source = document.createElement('source');
          source.src = attachment.url;
          source.type = attachment.mime;
          video.append(source);
          article.append(video);
          return;
        }
        const link = document.createElement('a');
        link.className = 'chat-attachment';
        link.href = attachment.url;
        link.textContent = attachment.name;
        article.append(link);
      });
      chatMessages.append(article);
      chatMessages.scrollTop = chatMessages.scrollHeight;
    };

    const pollMessages = async () => {
      if (!messagesUrl) return;
      try {
        const response = await fetch(messagesUrl);
        if (!response.ok) return;
        const data = await response.json();
        (data.messages || []).forEach((message) => {
          if (message.id > latestMessageId) {
            appendMessage(message);
            latestMessageId = message.id;
          }
        });
      } catch (error) {
        // Периодическое обновление не прерывает работу страницы.
      }
    };

    if (chatForm) {
      chatForm.addEventListener('submit', async (event) => {
        event.preventDefault();
        if (chatError) chatError.textContent = '';
        const submitButton = chatForm.querySelector('button[type="submit"]');
        if (submitButton) submitButton.disabled = true;
        try {
          const response = await fetch(sendUrl, {
            method: 'POST',
            body: new FormData(chatForm),
            headers: { 'X-Requested-With': 'Fetch' },
          });
          const data = await response.json();
          if (!response.ok) {
            if (chatError) chatError.textContent = data.error || 'Не удалось отправить сообщение';
            return;
          }
          appendMessage(data.message);
          if (data.message.id > latestMessageId) latestMessageId = data.message.id;
          chatForm.reset();
        } catch (error) {
          if (chatError) chatError.textContent = 'Не удалось отправить сообщение';
        } finally {
          if (submitButton) submitButton.disabled = false;
        }
      });
    }
    pollMessages();
    window.setInterval(pollMessages, 5000);
  }

  const getCsrfToken = () => {
    const meta = document.querySelector('meta[name="csrf-token"]');
    if (meta && meta.content) return meta.content;
    const input = document.querySelector('[name=csrfmiddlewaretoken]');
    if (input && input.value) return input.value;
    const match = document.cookie.match(/(?:^|; )csrftoken=([^;]+)/);
    return match ? decodeURIComponent(match[1]) : '';
  };

  const NCALAYER_WS_URL = 'ws://127.0.0.1:13579';
  const connectNcalayer = (timeoutMs = 3000) => new Promise((resolve, reject) => {
    let socket;
    let settled = false;
    const finish = (handler, value) => {
      if (settled) return;
      settled = true;
      window.clearTimeout(timer);
      handler(value);
    };
    try {
      socket = new WebSocket(NCALAYER_WS_URL);
    } catch (error) {
      reject(new Error('Не удалось открыть соединение с NCALayer.'));
      return;
    }
    const timer = window.setTimeout(() => {
      try { socket.close(); } catch (error) { /* ignore */ }
      finish(reject, new Error('NCALayer не отвечает на ' + NCALAYER_WS_URL + '. Запустите NCALayer и повторите попытку.'));
    }, timeoutMs);
    socket.addEventListener('open', () => finish(resolve, socket));
    socket.addEventListener('error', () => {
      try { socket.close(); } catch (error) { /* ignore */ }
      finish(reject, new Error('NCALayer недоступен. Установите и запустите NCALayer с портала НУЦ РК (https://ncl.pki.gov.kz/).'));
    });
  });

  const ncalayerSignCms = (socket, dataToSignBase64) => new Promise((resolve, reject) => {
    let settled = false;
    const finish = (handler, value) => {
      if (settled) return;
      settled = true;
      window.clearTimeout(timer);
      handler(value);
    };
    const timer = window.setTimeout(() => {
      finish(reject, new Error('Превышено время ожидания ответа NCALayer.'));
    }, 180000);
    socket.addEventListener('message', (event) => {
      let response;
      try {
        response = JSON.parse(event.data);
      } catch (error) {
        finish(reject, new Error('Некорректный ответ NCALayer.'));
        return;
      }
      if (Object.prototype.hasOwnProperty.call(response, 'status')) {
        if (!response.status) {
          const message = [response.code, response.message].filter(Boolean).join(': ');
          finish(reject, new Error(message || 'Ошибка NCALayer.'));
          return;
        }
        const body = response.body || {};
        if (!Object.prototype.hasOwnProperty.call(body, 'result')) {
          finish(reject, new Error('Подписание отменено пользователем.'));
          return;
        }
        let signature = body.result;
        if (Array.isArray(signature)) signature = signature[0];
        if (!signature) {
          finish(reject, new Error('NCALayer не вернул подпись.'));
          return;
        }
        finish(resolve, String(signature));
        return;
      }
      if (response.code !== '200') {
        finish(reject, new Error([response.code, response.message].filter(Boolean).join(': ') || 'Ошибка NCALayer.'));
        return;
      }
      finish(reject, new Error('Неожиданный формат ответа NCALayer.'));
    });
    socket.addEventListener('close', () => finish(reject, new Error('NCALayer закрыл соединение.')));
    socket.addEventListener('error', () => finish(reject, new Error('Ошибка взаимодействия с NCALayer.')));
    const request = {
      module: 'kz.gov.pki.knca.basics',
      method: 'sign',
      args: {
        allowedStorages: null,
        format: 'cms',
        data: dataToSignBase64,
        signingParams: {
          decode: true,
          encapsulate: false,
          digested: false,
        },
        signerParams: {
          extKeyUsageOids: [],
        },
        locale: 'ru',
      },
    };
    socket.send(JSON.stringify(request));
  });

  document.querySelectorAll('.eds-sign-button').forEach((button) => {
    button.addEventListener('click', async () => {
      const result = button.parentElement.querySelector('[data-eds-result]');
      const show = (text) => { if (result) result.textContent = text; };
      show('Проверка подключения NCALayer...');
      let socket;
      try {
        socket = await connectNcalayer();
      } catch (error) {
        show(error.message || 'NCALayer недоступен.');
        return;
      }

      show(button.dataset.attachmentId ? 'Подготовка операции подписания файла...' : 'Подготовка операции подписания...');
      const csrfToken = getCsrfToken();
      const form = new FormData();
      form.append('target_type', button.dataset.targetType);
      form.append('target_id', button.dataset.targetId);
      if (button.dataset.attachmentId) form.append('attachment_id', button.dataset.attachmentId);
      let prepared;
      try {
        const response = await fetch('/eds/prepare/', {
          method: 'POST',
          body: form,
          headers: { 'X-CSRFToken': csrfToken, 'X-Requested-With': 'Fetch' },
        });
        const data = await response.json();
        if (!response.ok) {
          try { socket.close(); } catch (error) { /* ignore */ }
          show(data.error || 'Не удалось подготовить операцию подписания.');
          return;
        }
        prepared = data;
      } catch (error) {
        try { socket.close(); } catch (closeError) { /* ignore */ }
        show('Не удалось подготовить серверную операцию подписи.');
        return;
      }

      show('Ожидание подписи в NCALayer... Подтвердите выбор ключа ЭЦП.');
      let signature;
      try {
        signature = await ncalayerSignCms(socket, prepared.data_to_sign);
      } catch (error) {
        try { socket.close(); } catch (closeError) { /* ignore */ }
        // Сообщаем серверу об отмене, чтобы операция не осталась в ожидании.
        try {
          const cancelForm = new FormData();
          cancelForm.append('operation_id', prepared.operation_id);
          cancelForm.append('signature', '');
          cancelForm.append('certificate', '{}');
          await fetch('/eds/verify/', {
            method: 'POST',
            body: cancelForm,
            headers: { 'X-CSRFToken': csrfToken, 'X-Requested-With': 'Fetch' },
          });
        } catch (cancelError) { /* ignore */ }
        show(error.message || 'Подписание не выполнено.');
        return;
      } finally {
        try { socket.close(); } catch (closeError) { /* ignore */ }
      }

      show('Отправка подписи на официальную проверку...');
      const verifyForm = new FormData();
      verifyForm.append('operation_id', prepared.operation_id);
      verifyForm.append('signature', signature);
      verifyForm.append('certificate', '{}');
      try {
        const response = await fetch('/eds/verify/', {
          method: 'POST',
          body: verifyForm,
          headers: { 'X-CSRFToken': csrfToken, 'X-Requested-With': 'Fetch' },
        });
        const data = await response.json();
        if (response.ok && data.verified) {
          show('Подпись подтверждена официальной проверкой. Обновление страницы...');
          window.setTimeout(() => window.location.reload(), 800);
          return;
        }
        show(data.reason || data.error || 'Подпись не подтверждена официальной проверкой.');
      } catch (error) {
        show('Не удалось отправить подпись на проверку.');
      }
    });
  });

  const edsLoginToggle = document.getElementById('edsLoginToggle');
  const edsLoginPanel = document.getElementById('edsLoginPanel');
  const edsLoginButton = document.getElementById('edsLoginButton');
  const edsLoginIdentifier = document.getElementById('edsLoginIdentifier');
  const edsLoginStatus = document.getElementById('edsLoginStatus');
  if (edsLoginToggle && edsLoginPanel && edsLoginButton && edsLoginIdentifier && edsLoginStatus) {
    const showLoginStatus = (text, state = '') => {
      edsLoginStatus.textContent = text;
      if (state) edsLoginStatus.dataset.state = state;
      else delete edsLoginStatus.dataset.state;
    };
    edsLoginToggle.addEventListener('click', () => {
      edsLoginPanel.hidden = !edsLoginPanel.hidden;
      edsLoginToggle.setAttribute('aria-expanded', String(!edsLoginPanel.hidden));
      if (!edsLoginPanel.hidden) edsLoginIdentifier.focus();
    });
    let loginBusy = false;
    edsLoginButton.addEventListener('click', async () => {
      if (loginBusy) return;
      const identifier = edsLoginIdentifier.value.trim();
      loginBusy = true;
      edsLoginButton.disabled = true;
      let socket;
      try {
        showLoginStatus('Проверка подключения NCALayer...', 'pending');
        try {
          socket = await connectNcalayer();
        } catch (error) {
          showLoginStatus(error.message || 'NCALayer недоступен.', 'error');
          return;
        }
        const csrfToken = getCsrfToken();
        const nextInput = document.getElementById('edsLoginNext');
        showLoginStatus('Подготовка одноразового задания для подписи...', 'pending');
        let challenge;
        try {
          const challengeForm = new FormData();
          challengeForm.append('identifier', identifier);
          const response = await fetch('/eds/auth/challenge/', {
            method: 'POST',
            body: challengeForm,
            headers: { 'X-CSRFToken': csrfToken, 'X-Requested-With': 'Fetch' },
          });
          const data = await response.json().catch(() => ({}));
          if (!response.ok) {
            showLoginStatus(data.error || 'Не удалось подготовить вход через ЭЦП.', 'error');
            return;
          }
          challenge = data;
        } catch (error) {
          showLoginStatus('Сервер входа недоступен. Повторите попытку.', 'error');
          return;
        }

        const sendVerify = (signature) => {
          const verifyForm = new FormData();
          verifyForm.append('challenge_id', challenge.challenge_id);
          verifyForm.append('signature', signature || '');
          verifyForm.append('certificate', '{}');
          if (nextInput && nextInput.value) verifyForm.append('next', nextInput.value);
          return fetch('/eds/auth/verify/', {
            method: 'POST',
            body: verifyForm,
            headers: { 'X-CSRFToken': csrfToken, 'X-Requested-With': 'Fetch' },
          });
        };

        showLoginStatus('Ожидание подписи в NCALayer... Подтвердите выбор ключа ЭЦП.', 'pending');
        let signature;
        try {
          signature = await ncalayerSignCms(socket, challenge.data_to_sign);
        } catch (error) {
          try { await sendVerify(''); } catch (cancelError) { /* ignore */ }
          showLoginStatus(error.message || 'Подписание не выполнено.', 'error');
          return;
        } finally {
          try { socket.close(); } catch (closeError) { /* ignore */ }
        }

        showLoginStatus('Отправка подписи на официальную проверку...', 'pending');
        let response;
        let data;
        try {
          response = await sendVerify(signature);
          data = await response.json().catch(() => ({}));
        } catch (error) {
          showLoginStatus('Не удалось отправить подпись на проверку.', 'error');
          return;
        }
        if (response.ok && data.authenticated) {
          showLoginStatus('Вход подтверждён официальной проверкой. Переход в систему...', 'success');
          window.location.assign(data.redirect_url || '/dashboard/');
          return;
        }
        showLoginStatus(data.reason || data.error || 'Вход через ЭЦП не подтверждён.', 'error');
      } finally {
        if (socket) { try { socket.close(); } catch (closeError) { /* ignore */ } }
        loginBusy = false;
        edsLoginButton.disabled = false;
      }
    });
  }

  const notificationToggle = document.getElementById('notificationToggle');
  const notificationDropdown = document.getElementById('notificationDropdown');
  if (notificationToggle && notificationDropdown) {
    notificationToggle.addEventListener('click', () => {
      notificationDropdown.hidden = !notificationDropdown.hidden;
      if (!notificationDropdown.hidden) fetch('/notifications/data/')
        .then((response) => response.ok ? response.json() : null)
        .then((data) => {
          if (!data) return;
          const dot = notificationToggle.querySelector('.notification-dot');
          if (dot) dot.hidden = data.unread === 0;
        })
        .catch(() => {});
    });
    document.addEventListener('click', (event) => {
      if (!notificationDropdown.contains(event.target) && event.target !== notificationToggle) {
        notificationDropdown.hidden = true;
      }
    });
  }

  const supportChat = document.getElementById('supportChat');
  if (supportChat) {
    const form = document.getElementById('supportChatForm');
    const container = document.getElementById('supportMessages');
    const errorBox = document.getElementById('supportChatError');
    let latestId = 0;
    container?.querySelectorAll('.chat-message').forEach((item) => {
      latestId = Math.max(latestId, Number(item.dataset.messageId || 0));
    });

    const appendSupportMessage = (message) => {
      container.querySelector('.empty-state')?.remove();
      const article = document.createElement('article');
      article.className = `chat-message${message.is_mine ? ' mine' : ''}`;
      article.dataset.messageId = message.id;
      const author = document.createElement('strong');
      author.textContent = message.author;
      const time = document.createElement('time');
      time.textContent = message.created_at;
      article.append(author, time);
      if (message.text) {
        const text = document.createElement('p');
        text.textContent = message.text;
        article.append(text);
      }
      (message.attachments || []).forEach((attachment) => {
        if ((attachment.mime || '').startsWith('image/')) {
          const imageLink = document.createElement('a');
          imageLink.className = 'chat-attachment';
          imageLink.href = attachment.url;
          imageLink.target = '_blank';
          const image = document.createElement('img');
          image.className = 'chat-image-preview';
          image.src = attachment.url;
          image.alt = attachment.name;
          imageLink.append(image);
          article.append(imageLink);
          return;
        }
        if ((attachment.mime || '').startsWith('video/')) {
          const video = document.createElement('video');
          video.className = 'chat-video-preview';
          video.controls = true;
          video.preload = 'metadata';
          const source = document.createElement('source');
          source.src = attachment.url;
          source.type = attachment.mime;
          video.append(source);
          article.append(video);
          return;
        }
        const link = document.createElement('a');
        link.className = 'chat-attachment';
        link.href = attachment.url;
        link.textContent = attachment.name;
        article.append(link);
      });
      container.append(article);
      container.scrollTop = container.scrollHeight;
    };

    const pollSupportMessages = async () => {
      try {
        const response = await fetch(supportChat.dataset.messagesUrl);
        if (!response.ok) return;
        const data = await response.json();
        (data.messages || []).forEach((message) => {
          if (message.id > latestId) {
            appendSupportMessage(message);
            latestId = message.id;
          }
        });
      } catch (error) {
        // Периодическое обновление не прерывает работу страницы.
      }
    };

    form?.addEventListener('submit', async (event) => {
      event.preventDefault();
      if (errorBox) errorBox.textContent = '';
      const submit = form.querySelector('button[type="submit"]');
      if (submit) submit.disabled = true;
      try {
        const response = await fetch(supportChat.dataset.sendUrl, {
          method: 'POST',
          body: new FormData(form),
          headers: { 'X-Requested-With': 'Fetch' },
        });
        const data = await response.json();
        if (!response.ok) {
          if (errorBox) errorBox.textContent = data.error || 'Не удалось отправить сообщение';
          return;
        }
        form.reset();
        await pollSupportMessages();
      } catch (error) {
        if (errorBox) errorBox.textContent = 'Не удалось отправить сообщение';
      } finally {
        if (submit) submit.disabled = false;
      }
    });
    pollSupportMessages();
    window.setInterval(pollSupportMessages, 5000);
  }
})();

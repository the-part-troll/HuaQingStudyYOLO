function setupRegistration(signup) {
    const email = signup.elements.email;
    const send = signup.querySelector('#send-code');
    const status = signup.querySelector('#code-status');

    function startCountdown(seconds) {
        const until = Date.now() + seconds * 1000;
        function tick() {
            const left = Math.ceil((until - Date.now()) / 1000);
            send.disabled = left > 0;
            send.textContent = left > 0 ? left + ' 秒后重发' : '重新发送';
            if (left > 0) setTimeout(tick, 1000);
        }
        tick();
    }
    if (Number(send.dataset.wait) > 0) startCountdown(Number(send.dataset.wait));

    email.addEventListener('input', () => {
        status.textContent = '';
        signup.elements.code.value = '';
    });

    send.addEventListener('click', async () => {
        if (!email.reportValidity()) return;
        send.disabled = true;
        send.textContent = '发送中…';
        email.readOnly = true;
        signup.querySelector('.submit').disabled = true;
        status.textContent = '';
        signup.querySelectorAll('[data-field="email"], [data-field="code"]').forEach(error => error.remove());
        try {
            const response = await fetch(send.dataset.url, {
                method: 'POST',
                headers: {'X-CSRFToken': signup.elements.csrfmiddlewaretoken.value},
                body: new URLSearchParams({email: email.value}),
            });
            const result = await response.json();
            status.classList.toggle('error-message', !response.ok);
            status.textContent = result.message;
            startCountdown(result.retry_after || 0);
            if (response.ok) {
                signup.elements.code.value = '';
                signup.elements.code.focus();
            }
        } catch {
            status.classList.add('error-message');
            status.textContent = '发送未完成，请刷新页面后重试。';
            startCountdown(0);
        } finally {
            email.readOnly = false;
            signup.querySelector('.submit').disabled = false;
        }
    });
}

const panel = document.querySelector('#account-panel');
if (panel) {
    const reopen = document.querySelector('#open-panel');
    const signup = panel.querySelector('#register');
    if (signup) setupRegistration(signup);

    function focusPanel() {
        const target = panel.querySelector('form:not([hidden]) input:not([type="hidden"])')
            || panel.querySelector('.recovery a');
        target?.focus({preventScroll: true});
    }

    function hidePasswords() {
        for (const button of panel.querySelectorAll('.reveal')) {
            button.previousElementSibling.type = 'password';
            button.title = '显示密码';
            button.setAttribute('aria-label', button.title);
        }
    }

    panel.addEventListener('click', event => {
        const button = event.target.closest('button, a');
        if (!button) return;
        if (button.classList.contains('reveal')) {
            const input = button.previousElementSibling;
            const reveal = input.type === 'password';
            input.type = reveal ? 'text' : 'password';
            button.title = reveal ? '隐藏密码' : '显示密码';
            button.setAttribute('aria-label', button.title);
        } else if (button.dataset.show) {
            event.preventDefault();
            hidePasswords();
            const form = document.getElementById(button.dataset.show);
            panel.querySelector('form:not([hidden])').hidden = true;
            form.hidden = false;
            panel.querySelector('.paper').scrollTop = 0;
            document.querySelector('#panel-title').textContent = form.id === 'register' ? '注册账号' : '用户登录';
            focusPanel();
        } else if (button.id === 'collapse') {
            hidePasswords();
            panel.hidden = true;
            reopen.hidden = false;
            reopen.focus({preventScroll: true});
        }
    });

    reopen.addEventListener('click', () => {
        reopen.hidden = true;
        panel.hidden = false;
        focusPanel();
    });
}

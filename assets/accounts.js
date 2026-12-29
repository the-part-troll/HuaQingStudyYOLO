const panel = document.querySelector('#account-panel');
if (panel) {
    const reopen = document.querySelector('#open-panel');
    const currentForm = () => panel.querySelector('form:not([hidden])');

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
            currentForm().hidden = true;
            form.hidden = false;
            document.querySelector('#panel-title').textContent = form.id === 'login' ? '用户登录' : '注册账号';
            form.elements.username.focus();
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
        currentForm().elements.username.focus({preventScroll: true});
    });
}

window.portalCredentials = function (form, portal) {
  const email = form.querySelector('[data-portal-email]');
  const secret = form.querySelector('[type=password]');
  const label = form.querySelector('[data-portal-secret-label]');
  let hosted = false;
  return {
    configure(health) {
      hosted = health.portal_auth === 'SUPABASE';
      email.closest('label').hidden = !hosted;
      email.disabled = !hosted;
      email.required = hosted;
      if (hosted) {
        secret.autocomplete = 'current-password';
        label.textContent = 'Supabase account password';
      }
    },
    async token() {
      if (!hosted) return secret.value.trim();
      const body = {portal, email: email.value.trim(), password: secret.value};
      secret.value = '';
      const response = await fetch('/api/v1/portal-login', {
        method: 'POST',
        headers: {'Content-Type': 'application/json'},
        body: JSON.stringify(body),
      });
      if (!response.ok) throw new Error('Sign-in failed. Check your account or try again shortly.');
      return (await response.json()).access_token;
    },
  };
};

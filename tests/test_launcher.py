from scripts import launcher


def test_mode_chooser_renders_when_online_credentials_are_missing(monkeypatch, tmp_path):
    monkeypatch.setattr(launcher, 'DATA', tmp_path)
    for key in ('SUPABASE_URL', 'SUPABASE_REFRESH_TOKEN'):
        monkeypatch.delenv(key, raising=False)

    page = launcher.page()

    assert 'Choose an execution mode' in page
    assert '/brand/wordmark.png' in page
    assert '✕ Supabase sign-in and storage' in page

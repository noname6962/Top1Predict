"""Dashboard for live TOP1 session collection and kart performance."""

import streamlit as st

from repository import get_repository
from ui import (DIRECTION_LABELS, TRACK_LABELS, TYPE_LABELS, latest_prediction,
                render_admin, render_comparison, render_ranking, render_sessions)


st.set_page_config(page_title='TOP1 Karting', page_icon='🏁', layout='wide', initial_sidebar_state='expanded')

st.markdown('''
<style>
@import url('https://fonts.googleapis.com/css2?family=Barlow:wght@400;500;600;700&family=Barlow+Condensed:wght@600;700&display=swap');
html, body, [class*="css"], [data-testid="stAppViewContainer"] {font-family: 'Barlow', sans-serif;}
[data-testid="stAppViewContainer"] {background: #101411; color: #edf3ed;}
[data-testid="stSidebar"] {background: #171d18; border-right: 1px solid #303b31;}
[data-testid="stHeader"] {background: #101411;}
[data-testid="stMainBlockContainer"] {max-width: 1280px; padding-top: 2.2rem;}
h1, h2, h3 {font-family: 'Barlow Condensed', sans-serif; letter-spacing: .01em;}
h1 {font-size: 3.4rem !important; line-height: 1.0 !important;}
[data-testid="stMetric"] {background: #1a241b; border: 1px solid #344735; border-radius: 10px; padding: 1rem;}
[data-testid="stMetricValue"] {font-family: 'Barlow Condensed', sans-serif; font-size: 1.5rem;}
[data-testid="stCaptionContainer"] {color: #aebcaf;}
.top1-kicker {color: #a9df67; font-size: .78rem; font-weight: 700; text-transform: uppercase; letter-spacing: .15em; margin-bottom: .5rem;}
.top1-rule {height: 2px; background: linear-gradient(90deg,#afe66f 0%,#4c6e41 28%,transparent 80%); margin: .8rem 0 1.3rem;}
@media (max-width: 640px) {h1 {font-size: 2.6rem !important;} [data-testid="stMainBlockContainer"] {padding-top: 1.3rem;}}
</style>
''', unsafe_allow_html=True)


def auth_state():
    try:
        logged_in = bool(st.user.is_logged_in)
        subject = str(st.user.get('sub', '')) if logged_in else ''
        issuer = str(st.user.get('iss', '')) if logged_in else ''
        settings = st.secrets.get('dashboard', {})
        expected = str(settings.get('admin_issuer', ''))
        allowed = settings.get('admin_subjects', [])
        if not isinstance(allowed, (list, tuple)):
            return logged_in, False, subject
        return logged_in, bool(subject and expected and issuer == expected and subject in allowed), subject
    except (AttributeError, FileNotFoundError, KeyError, TypeError):
        return False, False, ''


def main():
    logged_in, is_admin, subject = auth_state()
    try:
        repo = get_repository()
    except Exception:
        st.error('Nie udało się skonfigurować połączenia z danymi.')
        st.stop()

    with st.sidebar:
        st.markdown('<div class="top1-kicker">TOP1 KARTING</div>', unsafe_allow_html=True)
        st.title('Pit wall')
        st.caption('Analiza gokartów SR5')
        page = st.radio('Nawigacja', ['Ranking', 'Porównanie', 'Sesje', 'Administracja'])
        st.divider()
        if repo.connected:
            st.caption('Źródło danych skonfigurowane')
        else:
            st.caption('Źródło danych nie jest skonfigurowane')
        if logged_in:
            st.caption('Konto administratora' if is_admin else 'Zalogowano')
            if st.button('Wyloguj'):
                st.logout()

    st.markdown('<div class="top1-kicker">TOP1 KARTING · SR5</div>', unsafe_allow_html=True)
    st.title('Osiągi gokartów')
    st.markdown('<div class="top1-rule"></div>', unsafe_allow_html=True)

    if page in ('Ranking', 'Porównanie'):
        if not repo.connected:
            st.info('Połącz źródło danych, aby wyświetlić wyniki z kolektora.')
            return
        try:
            predictions = repo.list_predictions()
        except Exception:
            st.error('Nie udało się pobrać prognoz. Spróbuj ponownie później.')
            return
        # Repository returns published records newest first; only a known
        # configuration is used as the initial filter selection.
        latest = next((p for p in predictions if isinstance(p, dict)
                       and p.get('configuration') in ('indoor', 'outdoor')
                       and p.get('direction') in ('normal', 'reverse')), None)
        tracks = ['unknown', 'indoor', 'outdoor']
        directions = ['unknown', 'normal', 'reverse']
        types = ['race', 'training', 'qualifying']
        filter_a, filter_b, filter_c = st.columns(3)
        track = filter_a.selectbox('Tor', tracks, index=tracks.index(latest['configuration']) if latest else 0, format_func=lambda x: TRACK_LABELS[x])
        direction = filter_b.selectbox('Kierunek', directions, index=directions.index(latest['direction']) if latest else 0, format_func=lambda x: DIRECTION_LABELS[x])
        default_type = latest.get('run_type') if latest else None
        run_type = filter_c.selectbox('Rodzaj sesji', types, index=types.index(default_type) if default_type in types else 0, format_func=lambda x: TYPE_LABELS[x])
        prediction = latest_prediction(predictions, track, direction, run_type)
        if page == 'Ranking':
            render_ranking(prediction)
        else:
            render_comparison(prediction)
    elif page == 'Sesje':
        if not repo.connected:
            st.info('Połącz źródło danych, aby wyświetlić zapisane sesje.')
            return
        try:
            render_sessions(repo.list_sessions())
        except Exception:
            st.error('Nie udało się pobrać sesji. Spróbuj ponownie później.')
    else:
        if not logged_in:
            st.info('Panel zarządzania jest dostępny po zalogowaniu.')
            if st.button('Zaloguj jako administrator'):
                try:
                    st.login()
                except Exception:
                    st.error('Logowanie administratora wymaga konfiguracji dostawcy OIDC.')
        else:
            @st.fragment(run_every='10s')
            def administration():
                render_admin(repo, is_admin, subject)
            administration()


main()

"""Run on localhost only to discover the signed-in administrator's OIDC identity."""
import streamlit as st

st.title('Identyfikator administratora')
st.warning('Uruchamiaj tę stronę wyłącznie na swoim komputerze, na localhost.')
if not st.user.is_logged_in:
    st.button('Zaloguj się', on_click=st.login)
else:
    st.write('Issuer:', st.user.get('iss'))
    st.write('Subject:', st.user.get('sub'))
    st.button('Wyloguj się', on_click=st.logout)

"""Streamlit UI. Run with: streamlit run app.py"""

import streamlit as st

from skincare_agent import agent
from skincare_agent.agent import DISCLAIMER
from skincare_agent.profile import CONCERNS, PRODUCT_TYPES, SKIN_TYPES, ProfileError, SkinProfile

DEFAULT_TYPES = ["cleanser", "moisturizer", "sunscreen"]

st.set_page_config(page_title="Skincare picks", page_icon="🧴")
st.title("Skincare product picks")
st.info(DISCLAIMER)

with st.form("profile"):
    skin_type = st.selectbox("Skin type", SKIN_TYPES)
    concerns = st.multiselect("Concerns (cosmetic only)", CONCERNS)
    product_types = st.multiselect("Products you want", PRODUCT_TYPES, default=DEFAULT_TYPES)
    avoid = st.text_input("Ingredients to avoid (comma-separated)", placeholder="e.g. fragrance, alcohol")
    fragrance_free = st.checkbox("Fragrance-free only")
    vegan = st.checkbox("Vegan only")
    notes = st.text_area("Anything else? (optional)", max_chars=500)
    submitted = st.form_submit_button("Get recommendations")

if submitted:
    try:
        profile = SkinProfile(
            skin_type,
            concerns=concerns,
            product_types=product_types,
            avoid_ingredients=[a for a in avoid.split(",") if a.strip()],
            fragrance_free=fragrance_free,
            vegan=vegan,
            notes=notes,
        )
    except ProfileError as exc:
        st.error(str(exc))
        st.stop()

    with st.spinner("Finding products..."):
        result = agent.recommend(profile)

    sample_data = "synthetic" in result.data_source.lower()
    if result.mode == "rule-based":
        st.warning(
            "Rule-based results: these picks come from simple ingredient matching, "
            "not from Claude (no Anthropic API key is set, or the Claude run failed)."
        )
    if sample_data:
        st.warning(
            "Sample data: the app is using its built-in sample instead of the live product "
            "database, so these are made-up products, not real products you can buy."
        )
    for warning in result.warnings:
        if not warning.startswith("No Anthropic credentials"):  # already covered above
            st.warning(warning)

    st.subheader("Recommendations")
    if not result.recommendations:
        st.markdown("No products matched.")
    for rec in result.recommendations:
        st.markdown(f"**{rec.name}** ({rec.product_type})" + (f" by {rec.brand}" if rec.brand else ""))
        st.markdown("\n".join(f"- {reason}" for reason in rec.reasons))
        if not sample_data:
            st.markdown(f"[Product page]({rec.url})")
    st.markdown(result.summary)
    st.caption(f"Mode: {result.mode} · Data: {result.data_source}")
    st.info(DISCLAIMER)

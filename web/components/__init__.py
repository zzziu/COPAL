"""Streamlit UI Components"""
from web.components.query_input import render_query_input
from web.components.workflow_panel import render_workflow_panel
from web.components.status_panel import render_status_panel
from web.components.result_panel import render_result_panel
from web.components.about_sections import (
    render_research_streams_section,
    render_agents_section,
    render_stories_section,
    render_workflow_demo_section,
    render_tech_stack_section,
)
from web.components.text_scramble import render_text_scramble
from web.components.plan_card import render_plan_card
from web.components.footer import apply_sidebar_theme

__all__ = [
    "render_query_input",
    "render_workflow_panel",
    "render_status_panel",
    "render_result_panel",
    "render_text_scramble",
    "render_research_streams_section",
    "render_agents_section",
    "render_stories_section",
    "render_workflow_demo_section",
    "render_tech_stack_section",
    "render_plan_card",
    "apply_sidebar_theme",
]

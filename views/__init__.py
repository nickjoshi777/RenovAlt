# Views package
"""
Views package exporting modular view renderers for RenovAIte Germany:
- Authentication View (Login & Registration)
- User Project Dashboard View (Multiple projects portfolio)
- Project-Wise Chat View (Gemini conversational assistant)
- Project workspace pages: My building, Before and after, Renovation plan, Documents and offers
- 6-Step Bedroom Intake Wizard (Sections 01-06 & Stepper Navigation)
"""

try:
    from views.auth_view import render_auth_view
except ImportError:
    from .auth_view import render_auth_view

try:
    from views.dashboard_view import render_dashboard_view
except ImportError:
    from .dashboard_view import render_dashboard_view

try:
    from views.chat_view import render_chat_view
except ImportError:
    from .chat_view import render_chat_view

from views.building_view import render_building_view
from views.plan_view import render_plan_view
from views.documents_view import render_documents_view
from views.before_after_view import render_before_after_view

try:
    from views.navigation import render_top_navigation, render_bottom_navigation
except ImportError:
    from .navigation import render_top_navigation, render_bottom_navigation

try:
    from views.step_1_user import render_step_1
except ImportError:
    from .step_1_user import render_step_1

try:
    from views.step_2_building import render_step_2
except ImportError:
    from .step_2_building import render_step_2

try:
    from views.step_3_bedroom import render_step_3
except ImportError:
    from .step_3_bedroom import render_step_3

try:
    from views.step_4_now_twin import render_step_4
except ImportError:
    from .step_4_now_twin import render_step_4

try:
    from views.step_5_dream_twin import render_step_5
except ImportError:
    from .step_5_dream_twin import render_step_5

try:
    from views.step_6_guardrails import render_step_6
except ImportError:
    from .step_6_guardrails import render_step_6

try:
    from views.create_project_view import render_create_project_view
except ImportError:
    from .create_project_view import render_create_project_view


__all__ = [
    "render_auth_view",
    "render_dashboard_view",
    "render_chat_view",
    "render_building_view",
    "render_plan_view",
    "render_documents_view",
    "render_before_after_view",
    "render_create_project_view",
    "render_top_navigation",
    "render_bottom_navigation",
    "render_step_1",
    "render_step_2",
    "render_step_3",
    "render_step_4",
    "render_step_5",
    "render_step_6",
]

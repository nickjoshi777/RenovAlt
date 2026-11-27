# Services package
"""
Services package initialization exporting core application services:
- auth_service: User login, registration, and password hashing
- database: Persistent SQLite connection and schema migrations
- project_service: Project creation, numbering, listing, and deletion
- chat_service: Project-wise JSON chat storage, user/project directory resolution
- gemini_service: Google Gemini AI integration and prompt orchestration
"""

from .database import get_connection, init_database
from .auth_service import register_user, login_user, get_user_by_id
from .project_service import (
    create_project,
    get_user_projects,
    get_project_by_id,
    delete_project,
    get_user_next_project_number,
)
from .chat_service import (
    get_user_directory,
    get_project_directory,
    get_chat_history_path,
    init_project_chat,
    load_chat_history,
    save_chat_history,
    append_chat_message,
    clear_chat_history,
    get_project_message_count,
    delete_project_chat_directory,
)
from .gemini_service import (
    get_gemini_api_key,
    is_gemini_configured,
    save_gemini_api_key,
    generate_chat_response,
)

__all__ = [
    "get_connection",
    "init_database",
    "register_user",
    "login_user",
    "get_user_by_id",
    "create_project",
    "get_user_projects",
    "get_project_by_id",
    "delete_project",
    "get_user_next_project_number",
    "get_user_directory",
    "get_project_directory",
    "get_chat_history_path",
    "init_project_chat",
    "load_chat_history",
    "save_chat_history",
    "append_chat_message",
    "clear_chat_history",
    "get_project_message_count",
    "delete_project_chat_directory",
    "get_gemini_api_key",
    "is_gemini_configured",
    "save_gemini_api_key",
    "generate_chat_response",
]

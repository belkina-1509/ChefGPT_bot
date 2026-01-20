"""
Модуль для управления контекстом диалогов пользователей
"""
from typing import Dict, List, Optional
import logging
import json
from pathlib import Path

logger = logging.getLogger(__name__)

# Путь к файлу с системным промптом
SYSTEM_PROMPT_FILE = Path(__file__).parent / "prompts" / "system_prompt.json"


def load_system_prompt() -> str:
    """
    Загружает системный промпт из JSON файла.
    
    Returns:
        str: Системный промпт в виде строки
    """
    try:
        if SYSTEM_PROMPT_FILE.exists():
            with open(SYSTEM_PROMPT_FILE, 'r', encoding='utf-8') as f:
                data = json.load(f)
                system_prompt_data = data.get("system_prompt", {})
                
                # Формируем системный промпт из всех частей
                prompt_parts = []
                
                if "role" in system_prompt_data:
                    prompt_parts.append(system_prompt_data["role"])
                
                if "context" in system_prompt_data:
                    prompt_parts.append(f"\n\nКонтекст: {system_prompt_data['context']}")
                
                if "task" in system_prompt_data:
                    prompt_parts.append(f"\n\nЗадача: {system_prompt_data['task']}")
                
                if "output_format" in system_prompt_data:
                    output_format = system_prompt_data["output_format"]
                    prompt_parts.append(f"\n\nФормат ответа:")
                    if "strict_rule" in output_format:
                        prompt_parts.append(f"\n{output_format['strict_rule']}")
                    if "json_schema" in output_format:
                        schema = output_format["json_schema"]
                        prompt_parts.append(f"\nJSON должен содержать следующие поля:")
                        for key, value in schema.items():
                            if key != "example":  # Пропускаем example, обработаем отдельно
                                prompt_parts.append(f"- {key}: {value}")
                    if "example" in output_format:
                        example = output_format["example"]
                        if "valid_output" in example:
                            prompt_parts.append(f"\n\nПример валидного JSON ответа:")
                            prompt_parts.append(json.dumps(example["valid_output"], ensure_ascii=False, indent=2))
                
                system_prompt = "".join(prompt_parts)
                logger.info("✅ Системный промпт загружен из JSON файла")
                return system_prompt
        else:
            logger.warning(f"⚠️  Файл системного промпта не найден: {SYSTEM_PROMPT_FILE}")
            return "Вы - полезный AI-ассистент. Отвечайте на русском языке."
    except Exception as e:
        logger.error(f"❌ Ошибка при загрузке системного промпта: {e}")
        return "Вы - полезный AI-ассистент. Отвечайте на русском языке."


class ContextManager:
    """
    Менеджер контекста для хранения истории диалогов пользователей в памяти.
    Каждый пользователь имеет свой отдельный контекст.
    """
    
    def __init__(self, max_messages: int = 20):
        """
        Инициализация менеджера контекста.
        
        Args:
            max_messages: Максимальное количество сообщений в контексте одного пользователя
        """
        self.contexts: Dict[int, List[Dict[str, str]]] = {}
        self.max_messages = max_messages
        logger.info(f"ContextManager инициализирован (max_messages={max_messages})")
    
    def add_message(self, user_id: int, role: str, content: str) -> None:
        """
        Добавляет сообщение в контекст пользователя.
        
        Args:
            user_id: ID пользователя Telegram
            role: Роль сообщения ('user' или 'assistant')
            content: Содержание сообщения
        """
        if user_id not in self.contexts:
            self.contexts[user_id] = []
        
        self.contexts[user_id].append({
            "role": role,
            "content": content
        })
        
        # Ограничиваем размер контекста, оставляя последние max_messages сообщений
        if len(self.contexts[user_id]) > self.max_messages:
            # Оставляем системное сообщение (если есть) и последние max_messages-1 сообщений
            system_messages = [msg for msg in self.contexts[user_id] if msg["role"] == "system"]
            other_messages = [msg for msg in self.contexts[user_id] if msg["role"] != "system"]
            
            # Берем последние max_messages-1 сообщений (или все, если их меньше)
            keep_count = min(len(other_messages), self.max_messages - len(system_messages))
            if keep_count < len(other_messages):
                other_messages = other_messages[-keep_count:]
            
            self.contexts[user_id] = system_messages + other_messages
        
        logger.debug(f"Добавлено сообщение для пользователя {user_id} (role={role}, messages_count={len(self.contexts[user_id])})")
    
    def get_context(self, user_id: int) -> List[Dict[str, str]]:
        """
        Возвращает контекст пользователя.
        
        Args:
            user_id: ID пользователя Telegram
        
        Returns:
            Список сообщений в формате [{"role": "...", "content": "..."}, ...]
        """
        if user_id not in self.contexts:
            self.contexts[user_id] = []
            # Добавляем системное сообщение из JSON файла
            system_prompt = load_system_prompt()
            self.add_system_message(user_id, system_prompt)
        
        return self.contexts[user_id].copy()
    
    def clear_context(self, user_id: int) -> None:
        """
        Очищает контекст пользователя.
        
        Args:
            user_id: ID пользователя Telegram
        """
        if user_id in self.contexts:
            messages_count = len(self.contexts[user_id])
            self.contexts[user_id] = []
            logger.info(f"Контекст пользователя {user_id} очищен (было сообщений: {messages_count})")
        else:
            logger.debug(f"Попытка очистить контекст пользователя {user_id}, но контекст пуст")
    
    def add_system_message(self, user_id: int, content: str) -> None:
        """
        Добавляет или обновляет системное сообщение для пользователя.
        
        Args:
            user_id: ID пользователя Telegram
            content: Содержание системного сообщения
        """
        if user_id not in self.contexts:
            self.contexts[user_id] = []
        
        # Удаляем старое системное сообщение, если есть
        self.contexts[user_id] = [msg for msg in self.contexts[user_id] if msg["role"] != "system"]
        
        # Добавляем новое системное сообщение в начало
        self.contexts[user_id].insert(0, {
            "role": "system",
            "content": content
        })
        
        logger.debug(f"Добавлено системное сообщение для пользователя {user_id}")
    
    def get_message_count(self, user_id: int) -> int:
        """
        Возвращает количество сообщений в контексте пользователя.
        
        Args:
            user_id: ID пользователя Telegram
        
        Returns:
            Количество сообщений
        """
        if user_id not in self.contexts:
            return 0
        return len(self.contexts[user_id])
    
    def has_context(self, user_id: int) -> bool:
        """
        Проверяет, есть ли контекст у пользователя.
        
        Args:
            user_id: ID пользователя Telegram
        
        Returns:
            True, если контекст существует и не пуст
        """
        return user_id in self.contexts and len(self.contexts[user_id]) > 0

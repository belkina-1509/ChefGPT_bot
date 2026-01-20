"""
Модуль для работы с Gen API
"""
import logging
import aiohttp
import asyncio
from typing import Dict, List, Optional, Any
from datetime import datetime
from pathlib import Path
from config import GENAPI_KEY, GENAPI_URL, MODEL, TEMPERATURE, MAX_TOKENS, PRICE_INPUT_PER_1000, PRICE_OUTPUT_PER_1000

logger = logging.getLogger(__name__)

# Путь к файлу отчета
REPORT_FILE = Path("generation_report.md")

# Счетчик прогонов для логирования
_run_counter = 0

# Параметры polling
POLLING_INTERVAL = 2  # Интервал между запросами в секундах
MAX_POLLING_ATTEMPTS = 30  # Максимальное количество попыток (60 секунд максимум)


def _save_to_report(
    model: str,
    temperature: float,
    max_tokens: int,
    run_number: int,
    effect: str,
    cost: float
) -> None:
    """
    Сохраняет информацию о генерации в markdown файл отчета.
    
    Args:
        model: Название модели
        temperature: Температура генерации
        max_tokens: Максимальное количество токенов
        run_number: Номер прогона
        effect: Эффект генерации (сжатость/креативность)
        cost: Стоимость запроса
    """
    try:
        # Проверяем, существует ли файл, если нет - создаем заголовок таблицы
        if not REPORT_FILE.exists():
            with open(REPORT_FILE, 'w', encoding='utf-8') as f:
                f.write("# Отчет по генерациям\n\n")
                f.write(f"*Файл создан: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}*\n\n")
                f.write("| Модель | Temperature | Max Tokens | № прогона | Эффект | Стоимость (₽) |\n")
                f.write("|--------|-------------|------------|-----------|---------|----------------|\n")
        
        # Добавляем строку в таблицу
        with open(REPORT_FILE, 'a', encoding='utf-8') as f:
            f.write(f"| {model} | {temperature} | {max_tokens} | {run_number} | {effect} | {cost:.4f} |\n")
        
        logger.debug(f"📊 Данные сохранены в отчет: {REPORT_FILE}")
    except Exception as e:
        logger.warning(f"⚠️  Не удалось сохранить данные в отчет: {e}")


async def _poll_request_status(request_id: int, run_number: int) -> Optional[Dict[str, Any]]:
    """
    Опрашивает статус запроса до получения результата.
    
    Args:
        request_id: ID запроса
        run_number: Номер прогона для логирования
    
    Returns:
        dict с данными ответа или None при ошибке
    """
    headers = {
        'Content-Type': 'application/json',
        'Accept': 'application/json',
        'Authorization': f'Bearer {GENAPI_KEY}'
    }
    
    # Используем тот же POST эндпоинт для получения статуса
    # Отправляем request_id в теле запроса
    status_url = GENAPI_URL
    
    for attempt in range(1, MAX_POLLING_ATTEMPTS + 1):
        try:
            await asyncio.sleep(POLLING_INTERVAL)
            
            # Используем POST запрос с request_id в теле запроса
            try:
                async with aiohttp.ClientSession() as session:
                    async with session.post(
                        status_url,
                        json={"request_id": request_id},
                        headers=headers,
                        timeout=aiohttp.ClientTimeout(total=10)
                    ) as response:
                        if response.status == 200:
                            response_data = await response.json()
                            status = response_data.get("status", "unknown")
                            
                            logger.info(f"🔄 Polling #{attempt} для request_id {request_id}: status={status}")
                            
                            if status == "success" or status == "completed":
                                return response_data
                            elif status in ["failed", "error"]:
                                error_msg = response_data.get("result", response_data.get("error", "Неизвестная ошибка"))
                                if isinstance(error_msg, list):
                                    error_msg = "; ".join(error_msg)
                                logger.error(f"❌ Запрос {request_id} завершился с ошибкой: {error_msg}")
                                return None
                            # Если статус "processing" или "starting", продолжаем polling
                        else:
                            logger.warning(f"⚠️  Polling #{attempt}: HTTP {response.status}")
                            if response.status == 422:
                                # Пробуем GET запрос как альтернативу
                                try:
                                    async with session.get(
                                        status_url,
                                        params={"request_id": request_id},
                                        headers=headers,
                                        timeout=aiohttp.ClientTimeout(total=10)
                                    ) as get_response:
                                        if get_response.status == 200:
                                            response_data = await get_response.json()
                                            status = response_data.get("status", "unknown")
                                            
                                            logger.info(f"🔄 Polling #{attempt} (GET) для request_id {request_id}: status={status}")
                                            
                                            if status == "success" or status == "completed":
                                                return response_data
                                            elif status in ["failed", "error"]:
                                                error_msg = response_data.get("result", response_data.get("error", "Неизвестная ошибка"))
                                                if isinstance(error_msg, list):
                                                    error_msg = "; ".join(error_msg)
                                                logger.error(f"❌ Запрос {request_id} завершился с ошибкой: {error_msg}")
                                                return None
                                except Exception as e:
                                    logger.debug(f"⚠️  GET запрос также не сработал: {e}")
            except Exception as e:
                logger.warning(f"⚠️  Ошибка при polling #{attempt}: {e}")
                        
        except Exception as e:
            logger.warning(f"⚠️  Ошибка при polling #{attempt}: {e}")
        
        # Если достигли максимума попыток
        if attempt >= MAX_POLLING_ATTEMPTS:
            logger.error(f"❌ Превышено максимальное количество попыток polling для request_id {request_id}")
            return None
    
    return None


async def generate_response(
    messages: List[Dict[str, str]],
    temperature: float = TEMPERATURE,
    max_tokens: int = MAX_TOKENS
) -> Dict[str, Any]:
    """
    Генерирует ответ от Gen API на основе сообщений.
    
    Args:
        messages: Список сообщений в формате [{"role": "user/assistant", "content": "..."}, ...]
        temperature: Температура генерации (0.0-1.0)
        max_tokens: Максимальное количество токенов в ответе
    
    Returns:
        dict: Словарь с ключами:
            - 'response': str - ответ модели
            - 'input_tokens': int - количество входных токенов
            - 'output_tokens': int - количество выходных токенов
            - 'total_tokens': int - общее количество токенов
            - 'cost': float - стоимость запроса в рублях
            - 'request_id': str - ID запроса
            - 'status': str - статус запроса
            - 'error': Optional[str] - ошибка, если произошла
    """
    global _run_counter
    _run_counter += 1
    run_number = _run_counter
    
    # Подготовка запроса
    # Используем синхронный режим (is_sync: true) для получения ответа сразу без polling
    input_data = {
        "is_sync": True,  # Синхронный режим - ответ придет сразу
        "messages": messages,
        "model": MODEL,
        "temperature": temperature,
        "max_tokens": max_tokens,
        "stream": False,
        "n": 1
    }
    
    headers = {
        'Content-Type': 'application/json',
        'Accept': 'application/json',
        'Authorization': f'Bearer {GENAPI_KEY}'
    }
    
    # Логирование параметров запроса
    logger.info("=" * 80)
    logger.info(f"📤 ЗАПРОС #{run_number}")
    logger.info(f"   Модель: {MODEL}")
    logger.info(f"   Temperature: {temperature}")
    logger.info(f"   Max tokens: {max_tokens}")
    logger.info(f"   Количество сообщений в контексте: {len(messages)}")
    logger.info("=" * 80)
    
    try:
        async with aiohttp.ClientSession() as session:
            async with session.post(
                GENAPI_URL,
                json=input_data,
                headers=headers,
                timeout=aiohttp.ClientTimeout(total=60)
            ) as response:
                response_data = await response.json()
                
                # Логирование ответа
                logger.info(f"📥 ОТВЕТ #{run_number}")
                logger.info(f"   Status code: {response.status}")
                logger.info(f"   Response data: {response_data}")
                
                if response.status == 200:
                    request_id = response_data.get("request_id", "unknown")
                    
                    # В синхронном режиме (is_sync=true) ответ приходит сразу без поля "status"
                    # Структура: {"request_id": ..., "model": ..., "cost": ..., "response": [...]}
                    # Если есть поле "status", это асинхронный режим
                    if "status" in response_data:
                        status = response_data.get("status")
                        request_id = response_data.get("request_id", "unknown")
                        
                        # Если статус "starting", это означает, что запрос принят, но ответ еще не готов
                        # В реальном API может потребоваться polling для получения результата
                        # Для упрощения будем считать, что ответ приходит сразу
                        # Если статус "starting" и ответа нет, возвращаем сообщение об ожидании
                        
                        # Если is_sync=true, ответ должен прийти сразу со статусом "success"
                        # Если статус "processing" или "starting", это означает асинхронный режим - начинаем polling
                        if status in ["processing", "starting"]:
                            logger.info(f"⏳ Запрос #{run_number} в обработке (request_id={request_id}), начинаем polling...")
                            # Опрашиваем статус запроса
                            final_response_data = await _poll_request_status(request_id, run_number)
                            
                            if not final_response_data:
                                return {
                                    "response": "Превышено время ожидания ответа от API. Попробуйте еще раз.",
                                    "input_tokens": 0,
                                    "output_tokens": 0,
                                    "total_tokens": 0,
                                    "cost": 0.0,
                                    "request_id": request_id,
                                    "status": "timeout",
                                    "error": "Polling timeout"
                                }
                            
                            # Используем данные из финального ответа
                            response_data = final_response_data
                            status = response_data.get("status", "unknown")
                        
                        # Обрабатываем статусы "completed" и "success" (асинхронный режим)
                        if status == "completed" or status == "success":
                            # Извлекаем ответ из структуры (асинхронный режим - ответ в поле "output")
                            result_text = ""
                            
                            if "output" in response_data:
                                output = response_data["output"]
                                if isinstance(output, str):
                                    result_text = output
                                elif isinstance(output, dict):
                                    result_text = output.get("text", output.get("content", output.get("message", "")))
                                elif isinstance(output, list) and len(output) > 0:
                                    first_item = output[0]
                                    if isinstance(first_item, str):
                                        result_text = first_item
                                    elif isinstance(first_item, dict):
                                        result_text = first_item.get("text", first_item.get("content", ""))
                            
                            # Если ответ не найден, пробуем другие варианты
                            if not result_text:
                                if "response" in response_data:
                                    resp = response_data["response"]
                                    if isinstance(resp, str):
                                        result_text = resp
                                    elif isinstance(resp, list) and len(resp) > 0:
                                        first_item = resp[0]
                                        if isinstance(first_item, dict) and "message" in first_item:
                                            result_text = first_item["message"].get("content", "")
                                elif "content" in response_data:
                                    result_text = response_data["content"]
                                elif "message" in response_data:
                                    msg = response_data["message"]
                                    if isinstance(msg, str):
                                        result_text = msg
                                    elif isinstance(msg, dict) and "content" in msg:
                                        result_text = msg["content"]
                                elif "result" in response_data:
                                    # В случае ошибки результат может быть в поле "result"
                                    result = response_data["result"]
                                    if isinstance(result, list) and len(result) > 0:
                                        result_text = result[0] if isinstance(result[0], str) else str(result[0])
                                    elif isinstance(result, str):
                                        result_text = result
                            
                            # Извлекаем информацию о токенах
                            input_tokens = 0
                            output_tokens = 0
                            
                            if "usage" in response_data:
                                usage = response_data["usage"]
                                input_tokens = usage.get("prompt_tokens", usage.get("input_tokens", 0))
                                output_tokens = usage.get("completion_tokens", usage.get("output_tokens", 0))
                            elif "tokens" in response_data:
                                tokens = response_data["tokens"]
                                input_tokens = tokens.get("input", tokens.get("prompt", 0))
                                output_tokens = tokens.get("output", tokens.get("completion", 0))
                            
                            total_tokens = input_tokens + output_tokens
                            
                            # Расчет стоимости
                            input_cost = (input_tokens / 1000) * PRICE_INPUT_PER_1000
                            output_cost = (output_tokens / 1000) * PRICE_OUTPUT_PER_1000
                            total_cost = input_cost + output_cost
                            
                            # Определение эффекта (сжатость/креативность) на основе temperature
                            if temperature < 0.3:
                                effect = "сжатость/точность"
                            elif temperature < 0.7:
                                effect = "сбалансированность"
                            else:
                                effect = "креативность/разнообразие"
                            
                            # Логирование результатов
                            logger.info("=" * 80)
                            logger.info(f"✅ РЕЗУЛЬТАТ #{run_number}")
                            logger.info(f"   Модель: {MODEL}")
                            logger.info(f"   Temperature: {temperature}")
                            logger.info(f"   Max tokens: {max_tokens}")
                            logger.info(f"   № прогона: {run_number}")
                            logger.info(f"   Эффект: {effect}")
                            logger.info(f"   Общая стоимость: {total_cost:.4f} ₽")
                            logger.info(f"   Request ID: {request_id}")
                            logger.info(f"   Status: {status}")
                            logger.info("=" * 80)
                            
                            # Сохраняем в отчет (асинхронный режим)
                            _save_to_report(
                                model=MODEL,
                                temperature=temperature,
                                max_tokens=max_tokens,
                                run_number=run_number,
                                effect=effect,
                                cost=total_cost
                            )
                            
                            return {
                                "response": result_text if result_text else "Получен пустой ответ от API",
                                "input_tokens": input_tokens,
                                "output_tokens": output_tokens,
                                "total_tokens": total_tokens,
                                "cost": total_cost,
                                "request_id": request_id,
                                "status": status,
                                "error": None
                            }
                        else:
                            error_msg = f"Неожиданный статус: {status}"
                            logger.error(f"❌ ОШИБКА #{run_number}: {error_msg}")
                            return {
                                "response": f"Ошибка: {error_msg}",
                                "input_tokens": 0,
                                "output_tokens": 0,
                                "total_tokens": 0,
                                "cost": 0.0,
                                "request_id": request_id,
                                "status": status,
                                "error": error_msg
                            }
                    else:
                        # Синхронный режим (is_sync=true) - ответ приходит сразу без поля "status"
                        # Структура: {"request_id": ..., "model": ..., "cost": ..., "response": [...]}
                        result_text = ""
                        
                        # Извлекаем ответ из поля "response" (массив объектов)
                        if "response" in response_data and isinstance(response_data["response"], list):
                            response_list = response_data["response"]
                            if len(response_list) > 0:
                                first_response = response_list[0]
                                if isinstance(first_response, dict):
                                    # Ищем текст в message.content
                                    if "message" in first_response:
                                        message = first_response["message"]
                                        if isinstance(message, dict) and "content" in message:
                                            result_text = message["content"]
                                        elif isinstance(message, str):
                                            result_text = message
                                    # Или в других полях
                                    elif "content" in first_response:
                                        result_text = first_response["content"]
                                    elif "text" in first_response:
                                        result_text = first_response["text"]
                        elif "response" in response_data and isinstance(response_data["response"], str):
                            result_text = response_data["response"]
                        
                        # Извлекаем стоимость из API (токены API не возвращает)
                        api_cost = response_data.get("cost", 0.0)  # Стоимость из API
                        total_cost = api_cost
                        
                        # Определение эффекта (сжатость/креативность) на основе temperature
                        if temperature < 0.3:
                            effect = "сжатость/точность"
                        elif temperature < 0.7:
                            effect = "сбалансированность"
                        else:
                            effect = "креативность/разнообразие"
                        
                        # Логирование результатов
                        logger.info("=" * 80)
                        logger.info(f"✅ РЕЗУЛЬТАТ #{run_number} (синхронный режим)")
                        logger.info(f"   Модель: {response_data.get('model', MODEL)}")
                        logger.info(f"   Temperature: {temperature}")
                        logger.info(f"   Max tokens: {max_tokens}")
                        logger.info(f"   № прогона: {run_number}")
                        logger.info(f"   Эффект: {effect}")
                        logger.info(f"   Общая стоимость: {total_cost:.4f} ₽")
                        logger.info(f"   Request ID: {request_id}")
                        logger.info("=" * 80)
                        
                        # Сохраняем в отчет
                        _save_to_report(
                            model=response_data.get('model', MODEL),
                            temperature=temperature,
                            max_tokens=max_tokens,
                            run_number=run_number,
                            effect=effect,
                            cost=total_cost
                        )
                        
                        if not result_text:
                            error_msg = "Не удалось извлечь ответ из структуры API"
                            logger.error(f"❌ ОШИБКА #{run_number}: {error_msg}")
                            logger.error(f"   Полный ответ: {response_data}")
                            return {
                                "response": f"Ошибка: {error_msg}",
                                "input_tokens": 0,
                                "output_tokens": 0,
                                "total_tokens": 0,
                                "cost": total_cost,
                                "request_id": request_id,
                                "status": "success",
                                "error": error_msg
                            }
                        
                        return {
                            "response": result_text,
                            "input_tokens": 0,  # API не возвращает количество токенов
                            "output_tokens": 0,  # API не возвращает количество токенов
                            "total_tokens": 0,   # API не возвращает количество токенов
                            "cost": total_cost,
                            "request_id": request_id,
                            "status": "success",
                            "error": None
                        }
                else:
                    # Обработка ошибок валидации (422) и других ошибок
                    if response.status == 422:
                        # Извлекаем детали ошибок валидации
                        errors_validation = response_data.get('errors_validation', {})
                        error_details = []
                        for field, messages in errors_validation.items():
                            if isinstance(messages, list):
                                error_details.extend(messages)
                            else:
                                error_details.append(str(messages))
                        
                        error_msg = "Ошибка валидации запроса"
                        if error_details:
                            error_msg = "; ".join(error_details)
                        
                        logger.error(f"❌ ОШИБКА #{run_number}: HTTP {response.status} - {error_msg}")
                        logger.error(f"   Полный ответ: {response_data}")
                    else:
                        error_msg = f"HTTP {response.status}: {response_data.get('error', response_data.get('message', 'Unknown error'))}"
                        logger.error(f"❌ ОШИБКА #{run_number}: {error_msg}")
                    
                    return {
                        "response": f"Ошибка API: {error_msg}",
                        "input_tokens": 0,
                        "output_tokens": 0,
                        "total_tokens": 0,
                        "cost": 0.0,
                        "request_id": "unknown",
                        "status": "error",
                        "error": error_msg
                    }
                    
    except aiohttp.ClientError as e:
        error_msg = f"Ошибка сети: {str(e)}"
        logger.error(f"❌ ОШИБКА #{run_number}: {error_msg}", exc_info=True)
        return {
            "response": f"Ошибка сети: {str(e)}",
            "input_tokens": 0,
            "output_tokens": 0,
            "total_tokens": 0,
            "cost": 0.0,
            "request_id": "unknown",
            "status": "error",
            "error": error_msg
        }
    except Exception as e:
        error_msg = f"Неожиданная ошибка: {str(e)}"
        logger.error(f"❌ ОШИБКА #{run_number}: {error_msg}", exc_info=True)
        return {
            "response": f"Ошибка: {str(e)}",
            "input_tokens": 0,
            "output_tokens": 0,
            "total_tokens": 0,
            "cost": 0.0,
            "request_id": "unknown",
            "status": "error",
            "error": error_msg
        }

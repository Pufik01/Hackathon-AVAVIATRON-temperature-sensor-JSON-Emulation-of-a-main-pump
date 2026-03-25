import streamlit as st
import pandas as pd
import numpy as np
import time
from datetime import datetime
from dataclasses import dataclass
from typing import List


# ==========================================
# 1. ЛОГИКА ЭМУЛЯТОРА (BACKEND)
# ==========================================

@dataclass
class PumpState:
    """Хранение текущего состояния насоса"""
    rpm: float = 0.0
    pressure_in: float = 2.0
    pressure_out: float = 2.0
    temperature: float = 25.0
    vibration: float = 0.5
    power_consumption: float = 0.0
    efficiency: float = 0.0
    status: str = "STOP"
    wear_level: float = 0.0
    is_overheating: bool = False
    is_bearing_wear: bool = False
    emergency_stop_triggered: bool = False
    emergency_reason: str = ""
    pump_condition: float = 100.0
    min_condition_reached: float = 100.0  # Минимальное состояние (не восстанавливается)


class PumpEmulator:
    """Класс эмуляции магистрального насоса"""

    # Критические пороги
    TEMP_CRITICAL = 95.0
    TEMP_WARNING = 80.0
    TEMP_NORMAL = 60.0
    VIB_CRITICAL = 5.0
    VIB_NORMAL = 1.5
    RPM_NOMINAL = 3000.0
    RPM_MAX_OVERHEAT = 3500.0

    def __init__(self):
        self.state = PumpState()
        self.history: List[dict] = []
        self.target_rpm = 0.0
        self.runtime_seconds = 0

    def set_mode(self, mode: str):
        """Установка режима работы"""
        if mode == "START":
            self.state.status = "START"
            self.target_rpm = self.RPM_NOMINAL
        elif mode == "STOP":
            self.state.status = "STOP"
            self.target_rpm = 0.0
            # ✅ Сброс рабочих параметров при остановке
            self.state.rpm = 0.0
            self.state.pressure_out = 2.0
            self.state.power_consumption = 0.0
            self.state.efficiency = 0.0
            self.state.vibration = 0.5

    def reset_simulation(self):
        """Полный сброс симуляции к заводским параметрам"""
        self.state = PumpState()
        self.runtime_seconds = 0
        self.history = []
        self.target_rpm = 0.0

    def soft_reset(self):
        """Мягкий сброс при повторном запуске после STOP"""
        self.state.status = "START"
        self.target_rpm = self.RPM_NOMINAL
        self.state.emergency_stop_triggered = False
        self.state.emergency_reason = ""
        self.state.temperature = 25.0
        self.state.vibration = 0.5
        # ✅ wear_level и pump_condition НЕ сбрасываем

    def toggle_anomaly(self, anomaly_type: str, active: bool):
        """Включение/выключение аномалий"""
        if anomaly_type == "overheating":
            self.state.is_overheating = active
        elif anomaly_type == "bearing_wear":
            self.state.is_bearing_wear = active

    def _calculate_pump_condition(self):
        """Расчет общего состояния насоса (0-100%) - ТОЛЬКО УХУДШАЕТСЯ"""
        condition = 100.0

        # Влияние температуры на состояние
        if self.state.temperature > self.TEMP_NORMAL:
            temp_penalty = min(30, (self.state.temperature - self.TEMP_NORMAL) * 0.5)
            condition -= temp_penalty

        # Влияние вибрации на состояние
        if self.state.vibration > self.VIB_NORMAL:
            vib_penalty = min(30, (self.state.vibration - self.VIB_NORMAL) * 5)
            condition -= vib_penalty

        # Влияние износа на состояние (накапливается)
        wear_penalty = min(40, self.state.wear_level * 0.5)
        condition -= wear_penalty

        self.state.pump_condition = max(0, min(100, condition))

        # ✅ Запоминаем минимальное достигнутое состояние (не восстанавливается)
        if self.state.pump_condition < self.state.min_condition_reached:
            self.state.min_condition_reached = self.state.pump_condition

    def _calculate_physics(self):
        """Расчет физических параметров с учетом инерции"""

        # 1. Обороты
        if self.state.status == "STOP" or self.state.status == "EMERGENCY_STOP":
            # ✅ При аварийной остановке обороты ОБНУЛЯЮТСЯ
            self.state.rpm = 0.0
        else:
            # Плавный разгон/торможение к целевым оборотам
            if self.state.rpm < self.target_rpm:
                self.state.rpm += 50.0
            elif self.state.rpm > self.target_rpm:
                self.state.rpm -= 50.0

            # КОЛЕБАНИЯ оборотов в нормальном режиме
            if self.state.temperature <= self.TEMP_NORMAL and self.state.status in ["START", "RUN"]:
                noise_rpm = np.random.normal(0, 15)
                self.state.rpm += noise_rpm

            # 🔥 ПРИ ПЕРЕГРЕВЕ ОБОРОТЫ РАСТУТ (симптом неисправности)
            if self.state.is_overheating and self.state.temperature > self.TEMP_WARNING:
                overheat_boost = ((self.state.temperature - self.TEMP_WARNING) /
                                  (self.TEMP_CRITICAL - self.TEMP_WARNING)) * 500
                self.state.rpm = self.target_rpm + overheat_boost
                self.state.rpm = min(self.state.rpm, self.RPM_MAX_OVERHEAT)

            self.state.rpm = max(0, self.state.rpm)

        # 2. Давление (Закон подобия: P ~ n^2)
        base_pressure = 2.0
        if self.state.rpm > 0:
            ratio = self.state.rpm / self.RPM_NOMINAL
            self.state.pressure_out = base_pressure + (10.0 * (ratio ** 2))
        else:
            self.state.pressure_out = base_pressure

        # 3. Температура с ИНЕРЦИЕЙ ОХЛАЖДЕНИЯ
        ambient_temp = 25.0

        if self.state.status not in ["STOP", "EMERGENCY_STOP"] and self.state.rpm > 0:
            if self.state.is_overheating:
                # АНОМАЛИЯ: Температура растет до критической
                heat_gen = (self.state.rpm / self.RPM_NOMINAL) * 50.0
                cooling = 0.5
                self.state.temperature += (heat_gen - cooling) * 0.15
            else:
                # НОРМА: Температура стабилизируется на ~60°C
                target_temp = self.TEMP_NORMAL
                if self.state.temperature < target_temp:
                    self.state.temperature += 0.8
                elif self.state.temperature > target_temp:
                    self.state.temperature -= 0.3
        else:
            # Плавное остывание при остановке
            cooling_rate = 0.8
            if self.state.temperature > ambient_temp:
                self.state.temperature -= cooling_rate
            self.state.temperature = max(ambient_temp, self.state.temperature)

        # 4. Вибрация с ИНЕРЦИЕЙ ЗАТУХАНИЯ
        base_vib = 0.5
        noise = np.random.normal(0, 0.05)

        if self.state.status not in ["STOP", "EMERGENCY_STOP"] and self.state.rpm > 0:
            if self.state.is_bearing_wear:
                # ✅ АНОМАЛИЯ УСКОРЕНА: Вибрация растет быстрее
                self.state.wear_level += 0.15  # Было 0.08, стало 0.15 (почти в 2 раза быстрее)
                load_vib = (self.state.rpm / self.RPM_NOMINAL) * 1.5
                self.state.vibration = base_vib + load_vib + (self.state.wear_level * 0.2) + noise
            else:
                # НОРМА: Вибрация стабилизируется на ~1.5 мм/с с колебаниями
                target_vib = self.VIB_NORMAL
                if self.state.vibration < target_vib:
                    self.state.vibration += 0.05
                elif self.state.vibration > target_vib:
                    self.state.vibration -= 0.02
                self.state.vibration += noise
        else:
            # Плавное затухание вибрации при остановке
            if self.state.vibration > base_vib:
                self.state.vibration -= 0.15
            self.state.vibration = max(base_vib, self.state.vibration)

        self.state.vibration = max(0.1, self.state.vibration)

        # 5. Энергопотребление и КПД (сбрасываются в 0 при STOP)
        if self.state.status in ["STOP", "EMERGENCY_STOP"]:
            self.state.power_consumption = 0.0
            self.state.efficiency = 0.0
        else:
            max_power = 15.0
            load_factor = self.state.rpm / self.RPM_NOMINAL
            self.state.power_consumption = max_power * (load_factor ** 1.5) + 0.5

            useful_power = 12.0 * (load_factor ** 3) if load_factor > 0.2 else 0
            if self.state.power_consumption > 0:
                self.state.efficiency = (useful_power / self.state.power_consumption) * 100
            else:
                self.state.efficiency = 0.0

            self.state.efficiency = min(85.0, max(0.0, self.state.efficiency))

        # 6. Расчет состояния насоса (НЕ восстанавливается автоматически)
        self._calculate_pump_condition()

    def _check_critical_conditions(self):
        """Проверка критических условий для аварийной остановки"""

        if self.state.temperature >= self.TEMP_CRITICAL:
            self.state.status = "EMERGENCY_STOP"
            self.state.emergency_stop_triggered = True
            self.state.emergency_reason = f"Критическая температура: {self.state.temperature:.1f}°C"
            self.target_rpm = 0.0
            # ✅ Принудительное обнуление оборотов
            self.state.rpm = 0.0
            return True

        if self.state.vibration >= self.VIB_CRITICAL:
            self.state.status = "EMERGENCY_STOP"
            self.state.emergency_stop_triggered = True
            self.state.emergency_reason = f"Критическая вибрация: {self.state.vibration:.2f} мм/с"
            self.target_rpm = 0.0
            # ✅ Принудительное обнуление оборотов
            self.state.rpm = 0.0
            return True

        return False

    def step(self):
        """Один шаг симуляции"""
        if self.state.status in ["START", "RUN"]:
            self.runtime_seconds += 1

        self._calculate_physics()

        if self.state.status in ["START", "RUN"]:
            self._check_critical_conditions()

        # Сохранение в историю
        record = {
            "time": datetime.now().strftime("%H:%M:%S"),
            "rpm": round(self.state.rpm, 1),
            "pressure_out": round(self.state.pressure_out, 2),
            "temperature": round(self.state.temperature, 1),
            "vibration": round(self.state.vibration, 2),
            "power": round(self.state.power_consumption, 2),
            "efficiency": round(self.state.efficiency, 1),
            "condition": round(self.state.min_condition_reached, 1),  # Показываем минимальное
            "status": self.state.status
        }
        self.history.append(record)

        if len(self.history) > 50:
            self.history.pop(0)

        return self.state.emergency_stop_triggered


# ==========================================
# 2. ИНТЕРФЕЙС (STREAMLIT)
# ==========================================

st.set_page_config(page_title="Эмулятор Насоса", layout="wide")

# Инициализация сессии
if 'pump' not in st.session_state:
    st.session_state.pump = PumpEmulator()
if 'running' not in st.session_state:
    st.session_state.running = False

pump: PumpEmulator = st.session_state.pump

# Заголовок
st.title("🛢️ Эмулятор Магистрального Насоса")
st.markdown("---")

# Боковая панель управления
with st.sidebar:
    st.header("🎛️ Управление")

    col1, col2 = st.columns(2)
    with col1:
        if st.button("▶️ Пуск", use_container_width=True,
                     disabled=pump.state.status in ["RUN", "START"]):
            if pump.state.status in ["STOP", "EMERGENCY_STOP"]:
                pump.soft_reset()
            st.session_state.running = True
    with col2:
        if st.button("⏹️ Стоп", use_container_width=True,
                     disabled=pump.state.status == "STOP"):
            pump.set_mode("STOP")
            st.session_state.running = False

    if st.button("🔄 Сброс", use_container_width=True):
        pump.reset_simulation()
        pump.set_mode("STOP")
        st.session_state.running = False
        st.rerun()

    st.divider()
    st.subheader("⚠️ Аномалии")
    overheating = st.checkbox("Перегрев", value=pump.state.is_overheating)
    bearing_wear = st.checkbox("Износ подшипников", value=pump.state.is_bearing_wear)

    pump.toggle_anomaly("overheating", overheating)
    pump.toggle_anomaly("bearing_wear", bearing_wear)

    st.divider()
    st.info(f"⏱️ Время работы: {pump.runtime_seconds // 60} мин {pump.runtime_seconds % 60} сек")

    st.caption("💡 Включите аномалии для демонстрации аварийной остановки")

# Основная панель метрик
st.subheader("📈 Параметры системы")
m1, m2, m3, m4, m5 = st.columns(5)
m1.metric("Обороты", f"{pump.state.rpm:.0f} RPM")
m2.metric("Давление", f"{pump.state.pressure_out:.2f} Бар")
m3.metric("Температура", f"{pump.state.temperature:.1f} °C")
m4.metric("Вибрация", f"{pump.state.vibration:.2f} мм/с")

# Цветовая индикация для состояния насоса
condition_label = "OK"
if pump.state.min_condition_reached >= 80:
    condition_label = "OK"
elif pump.state.min_condition_reached >= 50:
    condition_label = "WARNING"
else:
    condition_label = "CRITICAL"

m5.metric("Состояние", f"{pump.state.min_condition_reached:.0f}%", delta=condition_label)

m6, m7 = st.columns(2)
m6.metric("Потребление", f"{pump.state.power_consumption:.2f} кВт")
m7.metric("КПД", f"{pump.state.efficiency:.1f} %")

# Статус системы
st.subheader("🖥️ Статус")
if pump.state.status == "EMERGENCY_STOP":
    st.error(f"🚨 АВАРИЙНАЯ ОСТАНОВКА!")
    st.error(f"Причина: {pump.state.emergency_reason}")
elif pump.state.status == "RUN":
    st.success(f"✅ СТАТУС: {pump.state.status}")
elif pump.state.status == "START":
    st.info(f"🔄 СТАТУС: {pump.state.status} (Разгон)")
else:
    st.info(f"⏸️ СТАТУС: {pump.state.status}")

# Индикатор состояния насоса (визуальный)
st.subheader("🔧 Состояние насоса")
if pump.state.min_condition_reached >= 80:
    st.progress(pump.state.min_condition_reached / 100, text="✅ Насос в хорошем состоянии")
elif pump.state.min_condition_reached >= 50:
    st.progress(pump.state.min_condition_reached / 100, text="⚠️ Требуется внимание")
else:
    st.progress(pump.state.min_condition_reached / 100, text="🚨 Критическое состояние!")

# Графики
st.subheader("📊 Мониторинг в реальном времени")

if len(pump.history) > 0:
    df = pd.DataFrame(pump.history)

    # График 1: Обороты и Давление
    chart1 = pd.DataFrame({
        "Время": df["time"],
        "Обороты": df["rpm"] / 30,
        "Давление": df["pressure_out"]
    })
    st.line_chart(chart1.set_index("Время"), use_container_width=True)

    # График 2: Температура и Вибрация
    chart2 = pd.DataFrame({
        "Время": df["time"],
        "Температура": df["temperature"],
        "Вибрация": df["vibration"] * 10
    })
    st.line_chart(chart2.set_index("Время"), use_container_width=True)
    st.caption(f"* Вибрация в масштабе 1:10 | Норма: {pump.TEMP_NORMAL}°C | Крит: {pump.TEMP_CRITICAL}°C")

    # График 3: Состояние насоса
    chart3 = pd.DataFrame({
        "Время": df["time"],
        "Состояние": df["condition"]
    })
    st.line_chart(chart3.set_index("Время"), use_container_width=True)
    st.caption("* Состояние насоса (0-100%) - ТОЛЬКО УХУДШАЕТСЯ, не восстанавливается")
else:
    st.warning("Запустите насос для сбора данных...")

# Автоматическое обновление
if st.session_state.running and pump.state.status not in ["STOP", "EMERGENCY_STOP"]:
    pump.step()
    time.sleep(0.5)
    st.rerun()
elif pump.state.emergency_stop_triggered:
    st.session_state.running = False
    st.error("🚨 Система автоматически остановлена из-за критической температуры!")
    st.info("💡 Нажмите 'Сброс' для полного сброса или 'Пуск' для перезапуска")
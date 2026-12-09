from aiogram.fsm.state import State, StatesGroup


class DoctorReg(StatesGroup):
    full_name = State()
    phone = State()
    specialty = State()
    workplace = State()


class NewReferral(StatesGroup):
    patient_name = State()
    confirm_voice_name = State()
    edit_voice_name = State()
    patient_phone = State()
    exam = State()
    custom_exam = State()


class RegistrarSearch(StatesGroup):
    query = State()


class AddExam(StatesGroup):
    name = State()
    bonus = State()


class EditBonus(StatesGroup):
    amount = State()


class AddRegistrar(StatesGroup):
    data = State()

class AddSuperadmin(StatesGroup):
    data = State()

class AddDoctor(StatesGroup):
    data = State()

class EditDoctorProfile(StatesGroup):
    specialty = State()
    workplace = State()

class AddAdmin(StatesGroup):
    data = State()

class PartialPayment(StatesGroup):
    amount = State()

class EditReferral(StatesGroup):
    name = State()
    phone = State()

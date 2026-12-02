from shared import is_valid_hr_date


def test_is_valid_hr_date_accepts_supported_formats():
    assert is_valid_hr_date('01.02.2024')
    assert is_valid_hr_date('2024-02-01')


def test_is_valid_hr_date_rejects_invalid_values():
    assert not is_valid_hr_date('32.01.2024')
    assert not is_valid_hr_date('2024-13-01')
    assert not is_valid_hr_date('2024/01/01')
    assert not is_valid_hr_date('')
    assert not is_valid_hr_date(None)

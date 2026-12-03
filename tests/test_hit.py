"""Tests for scripts/hit.py"""
import pytest
from scripts import hit as mod
from scripts.hit import Hit

def test_single_roundtrip():
    h = Hit.single(50, 'fire'); assert h.total == 50 and h.primary == 'fire' and h.isSingleType
    h.damage = 80; assert h.parts == {'fire': 80}
def test_primary_and_ties():
    h = Hit(parts={'physical': 40, 'chaos': 80}); assert h.primary == 'chaos'
    assert Hit(parts={'fire': 10, 'cold': 10}).primary == 'fire'
def test_convert_keeps_total_gain_raises():
    h = Hit.single(100, 'physical').convert('physical', 'fire', 0.3)
    assert h.parts == pytest.approx({'physical': 70, 'fire': 30}) and h.total == pytest.approx(100)
    h.gainAsExtra('physical', 'cold', 0.2); assert h.total == pytest.approx(114)
def test_convert_full_removes_source():
    assert Hit.single(10).convert('physical', 'fire', 1.0).parts == pytest.approx({'fire': 10})
def test_damage_setter_keeps_mix():
    h = Hit(parts={'physical': 70, 'fire': 30}); h.damage = 50
    assert h.parts == pytest.approx({'physical': 35, 'fire': 15})
def test_type_setter_collapses():
    h = Hit(parts={'physical': 70, 'fire': 30}); h.damageType = 'cold'; assert h.parts == {'cold': 100}
def test_reduce_skips_ignored_and_clamps():
    h = Hit(parts={'physical': 60, 'fire': 20, 'ethereal': 20})
    assert h.reduce(40, mod.IGNORES_ARMOUR) == pytest.approx(40)
    assert h.parts == pytest.approx({'physical': 30, 'fire': 10, 'ethereal': 20})
    assert h.reduce(999, mod.IGNORES_ARMOUR) == pytest.approx(40) and h.parts == pytest.approx({'ethereal': 20})
def test_nullify():
    h = Hit(parts={'physical': 60, 'ethereal': 20}); assert h.nullify(mod.IGNORES_BLOCK) == 60
    assert h.parts == {'ethereal': 20}
def test_resistance_per_part_and_true():
    h = Hit(parts={'physical': 100, 'fire': 100, 'true': 10})
    t, per = h.afterResistance({'physical': 0.0, 'fire': 0.5, 'true': 0.9}.get)
    assert t == pytest.approx(160)
def test_unknown_type_rejected():
    with pytest.raises(ValueError): Hit.single(5, 'phyiscal')
    with pytest.raises(ValueError): Hit().add('heal', 5)
def test_has_share_describe_copy():
    h = Hit(parts={'physical': 84.2, 'fire': 35.6})
    assert h.has('fire') and h.has('fire', 0.25) and not h.has('fire', 0.5) and not h.has('cold')
    assert h.describe() == '84 Physical, 36 Fire'
    c = h.copy(); c.add('fire', 100); assert h.amount('fire') == pytest.approx(35.6)
def test_empty_hit():
    h = Hit(); assert h.total == 0 and h.primary == 'physical' and h.describe() == '0'
    h.damage = 5; assert h.parts == {'physical': 5}
def test_single_type_matches_old_maths():
    h = Hit.single(100, 'fire'); t, _ = h.afterResistance(lambda _: 0.25); assert t == 75

def test_validation_runs_on_construction():
    with pytest.raises(ValueError): Hit(parts={'phyiscal': 5})
def test_copy_tags_stay_a_set():
    h = Hit.single(5); h.tags.add('x'); assert isinstance(h.copy().tags, set)
def test_resistance_per_part_exact():
    h = Hit(parts={'physical': 100, 'fire': 100})
    t, per = h.afterResistance({'physical': 0.0, 'fire': 0.5}.get)
    assert per == {'physical': 100, 'fire': 50} and t == 150
def test_convert_all_to_fire_does_not_compound():
    h = Hit(parts={'physical': 100, 'cold': 100, 'fire': 100}); h.convert('all', 'fire', 0.5)
    assert h.parts == pytest.approx({'physical': 50, 'cold': 50, 'fire': 200})
def test_convert_missing_source_is_harmless():
    h = Hit.single(100, 'physical'); h.convert('elemental', 'fire', 0.5); assert h.parts == {'physical': 100}
def test_convert_group_target_rejected_or_ignored():
    h = Hit.single(100); h.convert('physical', 'elemental', 0.5)
    assert h.parts == {'physical': 100}
def test_gain_all_to_chaos():
    h = Hit(parts={'physical': 100, 'fire': 50}).gainAsExtra('all', 'chaos', 0.2)
    assert h.parts['chaos'] == pytest.approx(30)

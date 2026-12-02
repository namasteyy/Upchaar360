"""Clinical decision support: allergy and drug-interaction checks, and symptom-based search."""
import re
from itertools import combinations

from models import Drug, DrugInteraction

# Allergy words patients commonly write, mapped to the generics they cover
ALLERGY_CLASSES = {
    'penicillin': {'amoxicillin', 'ampicillin', 'penicillin', 'cloxacillin'},
    'nsaid': {'ibuprofen', 'aspirin', 'diclofenac', 'naproxen'},
    'aspirin': {'aspirin'},
    'macrolide': {'azithromycin', 'clarithromycin', 'erythromycin'},
    'sulfa': {'sulfamethoxazole', 'sulfasalazine'},
    'statin': {'atorvastatin', 'rosuvastatin', 'simvastatin'},
}

SYMPTOM_DEPARTMENTS = {
    'chest pain': 'Cardiology', 'palpitation': 'Cardiology', 'heart': 'Cardiology', 'blood pressure': 'Cardiology',
    'bp': 'Cardiology', 'breathless': 'Cardiology',
    'headache': 'Neurology', 'migraine': 'Neurology', 'seizure': 'Neurology', 'dizziness': 'Neurology',
    'numbness': 'Neurology', 'stroke': 'Neurology',
    'child': 'Pediatrics', 'baby': 'Pediatrics', 'infant': 'Pediatrics', 'vaccination': 'Pediatrics',
    'fracture': 'Orthopedics', 'bone': 'Orthopedics', 'joint': 'Orthopedics', 'back pain': 'Orthopedics',
    'knee': 'Orthopedics', 'sprain': 'Orthopedics',
    'fever': 'General medicine', 'cold': 'General medicine', 'cough': 'General medicine',
    'diabetes': 'General medicine', 'stomach': 'General medicine', 'weakness': 'General medicine',
}


def departments_for_symptom(text):
    text = (text or '').lower()
    return sorted({dept for word, dept in SYMPTOM_DEPARTMENTS.items() if re.search(rf'\b{re.escape(word)}\b', text)})


def _generic_for(name):
    drug = Drug.query.filter(Drug.name.ilike(name)).first() or Drug.query.filter(Drug.generic_name.ilike(name)).first()
    return (drug.generic_name.lower() if drug else name.lower()), drug


def check_prescription(patient, drug_names):
    """Return a list of warning strings for allergies and interactions."""
    warnings = []
    allergies = (patient.allergies or '').lower()
    generics = []
    for name in drug_names:
        generic, _ = _generic_for(name)
        generics.append((name, generic))
        if not allergies:
            continue
        if generic and re.search(rf'\b{re.escape(generic)}\b', allergies):
            warnings.append(f'ALLERGY: patient is allergic to {generic} ({name}).')
            continue
        for word, members in ALLERGY_CLASSES.items():
            if word in allergies and generic in members:
                warnings.append(f'ALLERGY: {name} ({generic}) belongs to the "{word}" group the patient is allergic to.')
    for (n1, g1), (n2, g2) in combinations(generics, 2):
        a, b = sorted((g1, g2))
        hit = DrugInteraction.query.filter_by(generic_a=a, generic_b=b).first()
        if hit:
            warnings.append(f'INTERACTION ({hit.severity}): {n1} + {n2} - {hit.description}')
    return warnings

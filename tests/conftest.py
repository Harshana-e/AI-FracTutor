import os, sys
import pytest
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))
from fractutor.ontology_service import OntologyService


@pytest.fixture(scope="session")
def kb():
    return OntologyService(use_reasoner=True)

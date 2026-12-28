"""Suíte de testes unitários do OmniRTKSync."""

# Rodando como pacote (`python -m unittest tests.test_x`, pytest), é por aqui que
# a suíte passa primeiro: o módulo abaixo aponta HOME e HOST_HOME para uma pasta
# temporária antes de qualquer teste. Com `unittest discover -s tests` este
# arquivo não é importado, e o mesmo módulo entra como um teste qualquer.
from . import test_isolated_home  # noqa: F401

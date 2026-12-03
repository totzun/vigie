"""Registre des connecteurs. Pour ajouter une source : une classe `Source` ici + une
entrée sous `sources:` dans config/vigie.yaml."""

from .atexo import Atexo
from .boamp import Boamp
from .decp import Decp
from .ted import Ted

CONNECTEURS = {c.nom: c for c in (Boamp, Ted, Decp, Atexo)}

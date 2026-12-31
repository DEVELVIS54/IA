"""Lecture du corps JSON des demandes, sans erreur 500 sur un JSON piégé.

Un JSON imbriqué des milliers de fois (« [[[[[[… ») fait dépasser à Python sa limite de
récursion. DRF ne rattrape que les erreurs de format (ValueError) : celle-ci devenait une
erreur 500, avec une longue trace écrite dans les journaux à chaque demande. Un robot pouvait
ainsi remplir les journaux de Render et cacher une vraie attaque dans le bruit.
"""
from rest_framework.exceptions import ParseError
from rest_framework.parsers import JSONParser


class JSONParserSur(JSONParser):
    def parse(self, stream, media_type=None, parser_context=None):
        try:
            return super().parse(stream, media_type, parser_context)
        except RecursionError:
            raise ParseError('JSON trop imbriqué.')

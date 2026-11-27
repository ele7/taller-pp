from datetime import datetime

from django.core.serializers.json import Deserializer, DjangoJSONEncoder
from django.core.serializers.json import Serializer as DjangoJSONSerializer


class Encoder(DjangoJSONEncoder):
    def default(self, valor):
        if isinstance(valor, datetime):
            return valor.isoformat()
        return super().default(valor)


class Serializer(DjangoJSONSerializer):
    def start_serialization(self):
        self.options.setdefault("cls", Encoder)
        super().start_serialization()

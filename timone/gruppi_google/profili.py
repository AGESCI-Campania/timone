"""Le impostazioni dei gruppi secondo il profilo (D-59, D-73). In Google i booleani sono stringhe."""

from .models import MailingList

COMUNI = {
    "allowExternalMembers": "true",
    "whoCanJoin": "INVITED_CAN_JOIN",
    "whoCanModerateMembers": "OWNERS_AND_MANAGERS",
    "whoCanLeaveGroup": "ALL_MEMBERS_CAN_LEAVE",
    "whoCanViewMembership": "ALL_MANAGERS_CAN_VIEW",
    "whoCanViewGroup": "ALL_MEMBERS_CAN_VIEW",
    "whoCanDiscoverGroup": "ALL_MEMBERS_CAN_DISCOVER",
    "includeInGlobalAddressList": "false",
    "whoCanModerateContent": "OWNERS_AND_MANAGERS",
}
PER_PROFILO = {
    MailingList.Profilo.AVVISI: {
        "whoCanPostMessage": "ALL_MANAGERS_CAN_POST",
        "messageModerationLevel": "MODERATE_NONE",
        "replyTo": "REPLY_TO_SENDER",
    },
    MailingList.Profilo.DISCUSSIONE: {
        "whoCanPostMessage": "ANYONE_CAN_POST",
        "messageModerationLevel": "MODERATE_NON_MEMBERS",
        "replyTo": "REPLY_TO_LIST",
    },
}
DESCRIZIONI = {
    "allowExternalMembers": "indirizzi esterni al dominio ammessi",
    "whoCanJoin": "si entra solo da Timone o dai gestori",
    "whoCanModerateMembers": "i membri li cambiano solo i gestori",
    "whoCanLeaveGroup": "ognuno può uscire da solo",
    "whoCanViewMembership": "l'elenco dei membri lo vedono solo i gestori",
    "whoCanViewGroup": "le conversazioni le vedono solo i membri",
    "whoCanDiscoverGroup": "il gruppo lo trovano solo i membri",
    "includeInGlobalAddressList": "il gruppo non compare nella rubrica del dominio",
    "whoCanModerateContent": "i messaggi in attesa li approvano i gestori",
    "whoCanPostMessage": "chi può scrivere",
    "messageModerationLevel": "quali messaggi aspettano l'approvazione",
    "replyTo": "a chi vanno le risposte",
}


def impostazioni_di(lista: MailingList) -> dict[str, str]:
    return {**COMUNI, **PER_PROFILO[MailingList.Profilo(lista.profilo)]}


def diverse(lista: MailingList, attuali: dict[str, str]) -> dict[str, str]:
    """Solo i campi da cambiare."""
    return {
        campo: valore
        for campo, valore in impostazioni_di(lista).items()
        if str(attuali.get(campo, "")).lower() != valore.lower()
    }

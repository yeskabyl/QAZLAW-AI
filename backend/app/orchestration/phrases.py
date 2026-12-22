"""Fixed sentences that code puts into a report, in the three languages.

A model never writes these. The Kazakh texts have not been proofread by a native speaker yet.
"""

from collections.abc import Mapping
from enum import StrEnum
from types import MappingProxyType

from app.schemas.base import AgentId, Language
from app.schemas.run import Failure

_RU, _KZ, _EN = Language.RU, Language.KZ, Language.EN


class Phrase(StrEnum):
    NOT_ADVICE = "not_advice"
    NOT_OFFICIAL = "not_official"
    TRANSLATION = "translation"
    COVERAGE = "coverage"
    AS_OF = "as_of"
    UNFINISHED = "unfinished"
    LEFT_OUT = "left_out"
    UNREVIEWED = "unreviewed"
    PARSING = "parsing"
    BLOCKED = "blocked"
    PLAIN = "plain"
    NOTHING_CONFIRMED = "nothing_confirmed"
    NOTHING_FOUND = "nothing_found"
    NO_SEARCH = "no_search"
    OUT_OF_SCOPE = "out_of_scope"
    NO_MODEL = "no_model"
    NO_MODEL_FOR_A_CONTRACT = "no_model_for_a_contract"
    REFUSED_BY_USER = "refused_by_user"


_TEXTS: Mapping[Phrase, Mapping[Language, str]] = MappingProxyType(
    {
        Phrase.NOT_ADVICE: {
            _RU: "Это автоматический анализ, а не консультация юриста. Перед важным решением покажите его "
            "юристу.",
            _KZ: "Бұл автоматты талдау, заңгердің кеңесі емес. Маңызды шешім қабылдамас бұрын оны заңгерге "
            "көрсетіңіз.",
            _EN: "This is an automated analysis, not legal advice. Show it to a lawyer before an important "
            "decision.",
        },
        Phrase.NOT_OFFICIAL: {
            _RU: "Тексты взяты из базы «Әділет» (adilet.zan.kz). Применять нужно официальные публикации, "
            "поэтому сверьте формулировку с ними.",
            _KZ: "Мәтіндер «Әділет» дерекқорынан (adilet.zan.kz) алынды. Ресми жарияланымдарды қолдану "
            "керек, сондықтан мәтінді солармен салыстырыңыз.",
            _EN: "The texts come from the Adilet database (adilet.zan.kz). Only official publications are "
            "authoritative, so compare the wording with them.",
        },
        Phrase.TRANSLATION: {
            _RU: "Цитаты приведены на языке закона. Их перевод в отчёте неофициальный.",
            _KZ: "Дәйексөздер заң тілінде берілген. Олардың есептегі аудармасы ресми емес.",
            _EN: "Quotes are in the language of the law, Russian or Kazakh. The English wording in this "
            "report is an unofficial translation.",
        },
        Phrase.COVERAGE: {
            _RU: "Поиск идёт только по этим актам: {titles}. Другие законы, подзаконные акты и судебная "
            "практика не проверялись.",
            _KZ: "Іздеу тек мына актілер бойынша жүреді: {titles}. Басқа заңдар, заңға тәуелді актілер "
            "және сот тәжірибесі тексерілген жоқ.",
            _EN: "The search covers only these acts: {titles}. Other laws, secondary legislation and court "
            "practice were not checked.",
        },
        Phrase.AS_OF: {
            _RU: "Законодательство показано на дату {date}.",
            _KZ: "Заңнама {date} күнгі жағдай бойынша көрсетілген.",
            _EN: "The law is shown as of {date}.",
        },
        Phrase.UNFINISHED: {
            _RU: "Выполнено не полностью: {what}. Причина: {why}.",
            _KZ: "Толық орындалмады: {what}. Себебі: {why}.",
            _EN: "Not completed: {what}. Reason: {why}.",
        },
        Phrase.LEFT_OUT: {
            _RU: "Не вошли в анализ из-за большого объёма: {items}.",
            _KZ: "Көлемі үлкен болғандықтан талдауға енбеді: {items}.",
            _EN: "Left out of the analysis because of their length: {items}.",
        },
        Phrase.UNREVIEWED: {
            _RU: "Эти пункты договора не проверены: {items}.",
            _KZ: "Шарттың мына тармақтары тексерілмеді: {items}.",
            _EN: "These clauses of the contract were not reviewed: {items}.",
        },
        Phrase.PARSING: {
            _RU: "Договор мог быть прочитан не полностью: {items}.",
            _KZ: "Шарт толық оқылмаған болуы мүмкін: {items}.",
            _EN: "The contract may not have been read completely: {items}.",
        },
        Phrase.BLOCKED: {
            _RU: "Часть утверждений не показана: они не прошли последнюю проверку ({count}).",
            _KZ: "Кейбір тұжырымдар көрсетілмеді: олар соңғы тексеруден өтпеді ({count}).",
            _EN: "Some statements are not shown because they did not pass the last check ({count}).",
        },
        Phrase.PLAIN: {
            _RU: "Связный текст отчёта не готов или не прошёл проверку. Поэтому утверждения показаны "
            "списком, без пояснений.",
            _KZ: "Есептің байланысқан мәтіні дайын емес немесе тексеруден өтпеді. Сондықтан тұжырымдар "
            "түсіндірмесіз, тізім түрінде көрсетілген.",
            _EN: "The written report is missing or did not pass the checks. So the statements are shown as a "
            "list, without explanations.",
        },
        Phrase.NOTHING_CONFIRMED: {
            _RU: "Подтвердить ответ не удалось. Ниже только найденные статьи, без выводов.",
            _KZ: "Жауапты растау мүмкін болмады. Төменде тек табылған баптар бар, қорытынды жоқ.",
            _EN: "No answer could be confirmed. Below are only the articles that were found, without "
            "conclusions.",
        },
        Phrase.NOTHING_FOUND: {
            _RU: "Подходящих статей закона найти не удалось.",
            _KZ: "Заңның лайықты баптарын табу мүмкін болмады.",
            _EN: "No suitable articles of the law could be found.",
        },
        Phrase.NO_SEARCH: {
            _RU: "Поиск по законодательству сейчас не работает, поэтому ответа нет. Повторите запрос позже.",
            _KZ: "Заңнамадан іздеу қазір жұмыс істемейді, сондықтан жауап жоқ. Сұрауды кейінірек қайталаңыз.",
            _EN: "The search in the legislation is not working at the moment, so there is no answer. Please "
            "try again later.",
        },
        Phrase.OUT_OF_SCOPE: {
            _RU: "Этот запрос вне задач системы. Она отвечает на вопросы о законодательстве Казахстана и "
            "проверяет договоры. Она ничего не отправляет, не подписывает и не подаёт от вашего имени.",
            _KZ: "Бұл сұрау жүйенің міндетіне кірмейді. Ол Қазақстан заңнамасы туралы сұрақтарға жауап "
            "береді және шарттарды тексереді. Ол сіздің атыңыздан ештеңе жібермейді, қол қоймайды және "
            "өтініш бермейді.",
            _EN: "This request is outside what the system does. It answers questions about the legislation "
            "of Kazakhstan and reviews contracts. It does not send, sign or file anything for you.",
        },
        Phrase.NO_MODEL: {
            _RU: "Языковая модель не подключена, поэтому анализа и выводов нет. Показаны статьи, которые по "
            "смыслу ближе всего к вопросу. Подходят ли они к вашей ситуации, никто не проверял.",
            _KZ: "Тілдік модель қосылмаған, сондықтан талдау мен қорытынды жоқ. Мағынасы бойынша сұраққа ең "
            "жақын баптар көрсетілген. Олардың сіздің жағдайыңызға сәйкестігін ешкім тексерген жоқ.",
            _EN: "No language model is connected, so there is no analysis and no conclusion. These are the "
            "articles whose meaning is closest to the question. Nobody has checked whether they fit your "
            "situation.",
        },
        Phrase.NO_MODEL_FOR_A_CONTRACT: {
            _RU: "Языковая модель не подключена, поэтому договор не проверен. Он только разделён на пункты, "
            "и к ним подобраны статьи, близкие по смыслу. Оценки рисков нет.",
            _KZ: "Тілдік модель қосылмаған, сондықтан шарт тексерілген жоқ. Ол тек тармақтарға бөлінді және "
            "оларға мағынасы жақын баптар таңдалды. Тәуекелдер бағаланған жоқ.",
            _EN: "No language model is connected, so the contract was not reviewed. It was only split into "
            "clauses, with articles that are close in meaning. Risks were not rated.",
        },
        Phrase.REFUSED_BY_USER: {
            _RU: "Вы не разрешили отправить текст договора поставщику модели, поэтому договор не проверен.",
            _KZ: "Сіз шарт мәтінін модель жеткізушісіне жіберуге рұқсат бермедіңіз, сондықтан шарт "
            "тексерілген жоқ.",
            _EN: "You did not allow the text to be sent to the model provider, so the contract was not "
            "reviewed.",
        },
    }
)

_WORK: Mapping[AgentId, Mapping[Language, str]] = MappingProxyType(
    {
        AgentId.ORCHESTRATOR: {_RU: "план работы", _KZ: "жұмыс жоспары", _EN: "the plan"},
        AgentId.LEGAL_RESEARCHER: {_RU: "поиск норм", _KZ: "нормаларды іздеу", _EN: "legal research"},
        AgentId.RETRIEVAL: {
            _RU: "поиск по законодательству",
            _KZ: "заңнамадан іздеу",
            _EN: "the search in the legislation",
        },
        AgentId.LEGAL_ANALYST: {_RU: "юридический анализ", _KZ: "құқықтық талдау", _EN: "the legal analysis"},
        AgentId.CONTRACT_REVIEWER: {
            _RU: "проверка пунктов договора",
            _KZ: "шарт тармақтарын тексеру",
            _EN: "the review of the clauses",
        },
        AgentId.COMPLIANCE: {
            _RU: "сравнение договора с законом",
            _KZ: "шартты заңмен салыстыру",
            _EN: "the comparison of the contract with the law",
        },
        AgentId.FACT_CHECKER: {
            _RU: "проверка утверждений",
            _KZ: "тұжырымдарды тексеру",
            _EN: "the check of the statements",
        },
        AgentId.RISK_ANALYST: {_RU: "оценка рисков", _KZ: "тәуекелдерді бағалау", _EN: "the risk rating"},
        AgentId.LEGAL_WRITER: {_RU: "текст отчёта", _KZ: "есеп мәтіні", _EN: "the text of the report"},
    }
)

_WHY: Mapping[Failure, Mapping[Language, str]] = MappingProxyType(
    {
        Failure.TIMEOUT: {_RU: "истекло время", _KZ: "уақыт бітті", _EN: "the time ran out"},
        Failure.RATE_LIMITED: {
            _RU: "сервис перегружен",
            _KZ: "сервис шамадан тыс жүктелген",
            _EN: "the service is overloaded",
        },
        Failure.UNAVAILABLE: {
            _RU: "сервис недоступен",
            _KZ: "сервис қолжетімсіз",
            _EN: "the service is not available",
        },
        Failure.INVALID_OUTPUT: {
            _RU: "модель не дала пригодного результата",
            _KZ: "модель жарамды нәтиже бермеді",
            _EN: "the model gave no usable result",
        },
        Failure.INVALID_INPUT: {
            _RU: "слишком большой объём данных",
            _KZ: "деректер көлемі тым үлкен",
            _EN: "there was too much data",
        },
        Failure.REFUSED: {
            _RU: "модель отказалась отвечать",
            _KZ: "модель жауап беруден бас тартты",
            _EN: "the model refused to answer",
        },
        Failure.PERMISSION_DENIED: {_RU: "нет разрешения", _KZ: "рұқсат жоқ", _EN: "no permission"},
        Failure.BUDGET_EXHAUSTED: {
            _RU: "достигнут лимит задачи",
            _KZ: "тапсырма шегіне жетті",
            _EN: "the limit of the task was reached",
        },
        Failure.CANCELLED: {_RU: "отменено", _KZ: "тоқтатылды", _EN: "cancelled"},
    }
)


def say(phrase: Phrase, language: Language, **values: object) -> str:
    return _TEXTS[phrase][language].format(**values)


def name_of_work(agent: AgentId, language: Language) -> str:
    return _WORK[agent][language]


def reason(failure: Failure | None, language: Language) -> str:
    return _WHY[failure or Failure.INVALID_OUTPUT][language]

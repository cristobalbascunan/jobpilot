from app.collectors.ashby import AshbyCollector
from app.collectors.base import Collector
from app.collectors.boards import HimalayasCollector, InfoJobsCollector, JobicyCollector
from app.collectors.feeds import PersonioCollector, TeamtailorCollector, WorkableCollector
from app.collectors.greenhouse import GreenhouseCollector
from app.collectors.lever import LeverCollector
from app.collectors.pages import CareersPageCollector, SuccessFactorsCollector
from app.collectors.smartrecruiters import SmartRecruitersCollector
from app.collectors.workday import WorkdayCollector
from app.enums import SourceType

COLLECTORS: dict[str, type[Collector]] = {
    SourceType.GREENHOUSE: GreenhouseCollector,
    SourceType.LEVER: LeverCollector,
    SourceType.ASHBY: AshbyCollector,
    SourceType.SMARTRECRUITERS: SmartRecruitersCollector,
    SourceType.TEAMTAILOR: TeamtailorCollector,
    SourceType.PERSONIO: PersonioCollector,
    SourceType.WORKABLE: WorkableCollector,
    SourceType.WORKDAY: WorkdayCollector,
    SourceType.SUCCESSFACTORS: SuccessFactorsCollector,
    SourceType.CAREERS_PAGE: CareersPageCollector,
    SourceType.HIMALAYAS: HimalayasCollector,
    SourceType.JOBICY: JobicyCollector,
    SourceType.INFOJOBS: InfoJobsCollector,
}

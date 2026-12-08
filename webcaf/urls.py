"""
URL configuration for webcaf project.

The `urlpatterns` list routes URLs to views. For more information please see:
    https://docs.djangoproject.com/en/5.1/topics/http/urls/
Examples:
Function views
    1. Add an import:  from my_app import views
    2. Add a URL to urlpatterns:  path('', views.home, name='home')
Class-based views
    1. Add an import:  from other_app.views import Home
    2. Add a URL to urlpatterns:  path('', Home.as_view(), name='home')
Including another URLconf
    1. Import the include() function: from django.urls import include, path
    2. Add a URL to urlpatterns:  path('blog/', include('blog.urls'))
"""

from django.contrib import admin
from django.urls import include, path
from django.views.generic import TemplateView
from govuk_onelogin_django.views import AuthView

from webcaf.webcaf.tip.views import (
    TipDetailView,
    TipIndexView,
    TipRecommendationActionView,
    TipRecommendationsView,
    TipReportView,
    TipReviewAnswersView,
    TipSubmissionConfirmationView,
    TipSubmitView,
)
from webcaf.webcaf.views import (
    AccountView,
    AuthenticationErrorView,
    ChangeActiveProfileView,
    CreateAssessmentProfileView,
    CreateAssessmentReviewTypeView,
    CreateAssessmentSystemView,
    CreateAssessmentView,
    EditAssessmentProfileView,
    EditAssessmentReviewTypeView,
    EditAssessmentSystemView,
    EditAssessmentView,
    ExportAssessmentTemplateView,
    Index,
    MyOrganisationView,
    ViewDraftAssessmentsView,
    ViewSubmittedAssessmentsView,
)
from webcaf.webcaf.views.assessor.review import (
    DownloadExcelReport,
    DownloadReport,
    EditReviewSystemView,
    FinaliseReview,
    ReopenReviewView,
    ReviewDetailView,
    ReviewHistoryView,
    ReviewIndexView,
    ShowReportView,
    SystemAndScopeView,
)
from webcaf.webcaf.views.assessor.review_assessment import (
    AddAreasOfGoodPracticeView,
    AddAreasOfImprovementView,
    AddCompanyDetailsView,
    AddIarPeriodView,
    AddObjectiveAreasOfGoodPracticeView,
    AddObjectiveAreasOfImprovementView,
    AddOutcomeRecommendationView,
    AddQualityOfEvidenceView,
    AddReviewMethodView,
    CreateReportView,
    ObjectiveSummaryView,
    OutcomeView,
    ShowReportConfirmation,
)
from webcaf.webcaf.views.cookies import CookieSettingsView
from webcaf.webcaf.views.general import logout_view
from webcaf.webcaf.views.one_login import OneLoginCallbackView
from webcaf.webcaf.views.sections import (
    DownloadSubmittedAssessmentPdf,
    SectionConfirmationView,
    ShowSubmissionConfirmationView,
    ViewSubmittedAssessment,
)
from webcaf.webcaf.views.session_expired import session_expired
from webcaf.webcaf.views.system import (
    CreateOrSkipSystemView,
    EditSystemView,
    SystemView,
    ViewSystemsView,
)
from webcaf.webcaf.views.two_factor_auth import Verify2FATokenView
from webcaf.webcaf.views.user_profiles import (
    CreateOrSkipUserProfileView,
    CreateUserProfileView,
    RemoveUserProfileView,
    UserProfilesView,
    UserProfileView,
)

tip_paths = (
    [  # Tip paths
        path("list/", TipIndexView.as_view(), name="list"),
        path("<int:pk>/", TipDetailView.as_view(), name="edit"),
        path("<int:pk>/review-answers", TipReviewAnswersView.as_view(), name="review-answers"),
        path("<int:pk>/view-report", TipReportView.as_view(), name="view-report"),
        path("<int:pk>/confirmation", TipSubmissionConfirmationView.as_view(), name="confirmation"),
        path(
            "<int:pk>/submit",
            TipSubmitView.as_view(),
            name="submit",
        ),
        path(
            "<int:pk>/recommendations/<str:recommendation_type>/",
            TipRecommendationsView.as_view(),
            name="recommendations",
        ),
        path(
            "<int:pk>/recommendation/<str:recommendation_type>/<str:recommendation_id>/",
            TipRecommendationActionView.as_view(),
            name="recommendation-action",
        ),
    ],
    "tip",
)

one_login_paths = (
    [
        path("login/", AuthView.as_view(), name="login"),
        path("callback/", OneLoginCallbackView.as_view(), name="callback"),
    ],
    "one_login",
)

urlpatterns = [
    path("my-account/", AccountView.as_view(), name="my-account"),
    path("my-account/view-draft-assessments/", ViewDraftAssessmentsView.as_view(), name="view-draft-assessments"),
    path("my-organisation/<int:id>/", MyOrganisationView.as_view(), name="my-organisation"),
    path("view-organisations/", ChangeActiveProfileView.as_view(), name="view-organisations"),
    path("change-organisation/", ChangeActiveProfileView.as_view(), name="change-organisation"),
    path("admin/", admin.site.urls),
    path("oidc/", include("mozilla_django_oidc.urls")),
    path("one-login/", include(one_login_paths)),
    #     Assessment paths
    path("create-draft-assessment/", CreateAssessmentView.as_view(), name="create-draft-assessment"),
    path("export-assessment-template/", ExportAssessmentTemplateView.as_view(), name="export-assessment-template"),
    path(
        "create-draft-assessment/profile", CreateAssessmentProfileView.as_view(), name="create-draft-assessment-profile"
    ),
    path("create-draft-assessment/system", CreateAssessmentSystemView.as_view(), name="create-draft-assessment-system"),
    path(
        "create-draft-assessment/review-type",
        CreateAssessmentReviewTypeView.as_view(),
        name="create-draft-assessment-choose-review-type",
    ),
    # Editing existing draft assessment
    # The overview has no form; the settings are changed on the pages below.
    path(
        "edit-draft-assessment/<int:assessment_id>/",
        EditAssessmentView.as_view(http_method_names=["get", "head", "options"]),
        name="edit-draft-assessment",
    ),
    path(
        "edit-draft-assessment/<int:assessment_id>/profile",
        EditAssessmentProfileView.as_view(),
        name="edit-draft-assessment-profile",
    ),
    path(
        "edit-draft-assessment/<int:assessment_id>/system",
        EditAssessmentSystemView.as_view(),
        name="edit-draft-assessment-system",
    ),
    path(
        "edit-draft-assessment/<int:assessment_id>/review-type",
        EditAssessmentReviewTypeView.as_view(),
        name="edit-draft-assessment-choose-review-type",
    ),
    path("objective-confirmation/", SectionConfirmationView.as_view(), name="objective-confirmation"),
    path("view-submitted-assessments/", ViewSubmittedAssessmentsView.as_view(), name="view-submitted-assessments"),
    path(
        "view-submitted-assessment/<int:assessment_id>",
        ViewSubmittedAssessment.as_view(),
        name="view-submitted-assessment",
    ),
    path(
        "download-submitted-assessment/<int:assessment_id>",
        DownloadSubmittedAssessmentPdf.as_view(),
        name="download-submitted-assessment",
    ),
    path(
        "show-submission-confirmation/", ShowSubmissionConfirmationView.as_view(), name="show-submission-confirmation"
    ),
    #     system paths
    path("create-new-system/", SystemView.as_view(), name="create-new-system"),
    path("edit-system/<int:system_id>/", EditSystemView.as_view(), name="edit-system"),
    path("view-systems/", ViewSystemsView.as_view(), name="view-systems"),
    path("create-or-skip-new-system/", CreateOrSkipSystemView.as_view(), name="create-or-skip-new-system"),
    #     User management paths
    path("create-new-profile/", CreateUserProfileView.as_view(), name="create-new-profile"),
    path("create-or-skip-new-profile/", CreateOrSkipUserProfileView.as_view(), name="create-or-skip-new-profile"),
    path("edit-profile/<int:user_profile_id>", UserProfileView.as_view(), name="edit-profile"),
    path("remove-profile/<int:user_profile_id>", RemoveUserProfileView.as_view(), name="remove-profile"),
    path("view-profiles/", UserProfilesView.as_view(), name="view-profiles"),
    # Public pages
    path("public/data-usage-policy/", TemplateView.as_view(template_name="data-policy.html"), name="data-usage-policy"),
    path("public/cookies/", CookieSettingsView.as_view(), name="cookies"),
    path("public/privacy/", TemplateView.as_view(template_name="privacy.html"), name="privacy"),
    path("public/help/", TemplateView.as_view(template_name="help.html"), name="help"),
    path("public/accessibility/", TemplateView.as_view(template_name="accessibility.html"), name="accessibility"),
    path(
        "robots.txt",
        TemplateView.as_view(template_name="robots.txt", content_type="text/plain"),
    ),
    path(
        "sitemap.xml",
        TemplateView.as_view(template_name="sitemap.xml", content_type="application/xml"),
    ),
    # Application pages that does not need login
    path("logout/", logout_view, name="logout"),
    path("", Index.as_view(), name="index"),
    path("review/", TemplateView.as_view(template_name="assessor-index.html"), name="assessor-index"),
    path("peer-review/", TemplateView.as_view(template_name="peer-review-index.html"), name="peer-review-index"),
    path("session-expired/", session_expired, name="session-expired"),
    path(
        "authentication-error/",
        AuthenticationErrorView.as_view(),
        name="authentication-error",
    ),
    path("verify-2fa-token/", Verify2FATokenView.as_view(), name="verify-2fa-token"),
    # Review paths
    path("review-list/", ReviewIndexView.as_view(), name="review-list"),
    path("review/<int:pk>/", ReviewDetailView.as_view(), name="edit-review"),
    path("review/<int:pk>/revisions", ReviewHistoryView.as_view(), name="review-history"),
    path("review/<int:pk>/finalise", FinaliseReview.as_view(), name="finalise-review"),
    path("review/<int:pk>/reopen", ReopenReviewView.as_view(), name="reopen-review"),
    path("review/<int:pk>/system-and-scope", SystemAndScopeView.as_view(), name="system-and-scope"),
    path("review/<int:pk>/system/<str:field_to_change>", EditReviewSystemView.as_view(), name="edit-review-system"),
    path(
        "review/<int:pk>/objective-summary/<str:objective_code>",
        ObjectiveSummaryView.as_view(),
        name="objective-summary",
    ),
    path(
        "review/<int:pk>/next-objective/<str:objective_code>",
        ObjectiveSummaryView.as_view(),
        name="next-objective-or-skip",
    ),
    path(
        "review/<int:pk>/outcome/<str:objective_code>/<str:outcome_code>",
        OutcomeView.as_view(),
        name="review-outcome",
    ),
    path(
        "review/<int:pk>/recommendations/<str:objective_code>/<str:outcome_code>",
        AddOutcomeRecommendationView.as_view(),
        name="review-outcome-recommendation",
    ),
    path(
        "review/<int:pk>/areas-of-improvement/<str:objective_code>/",
        AddObjectiveAreasOfImprovementView.as_view(),
        name="review-objective-areas-of-improvement",
    ),
    path(
        "review/<int:pk>/areas-of-good-practice/<str:objective_code>/",
        AddObjectiveAreasOfGoodPracticeView.as_view(),
        name="review-objective-areas-of-good-practice",
    ),
    path(
        "review/<int:pk>/areas-of-good-practice/",
        AddAreasOfGoodPracticeView.as_view(),
        name="areas-of-good-practice",
    ),
    path(
        "review/<int:pk>/areas-of-improvement/",
        AddAreasOfImprovementView.as_view(),
        name="areas-of-improvement",
    ),
    path(
        "review/<int:pk>/quality-of-evidence/",
        AddQualityOfEvidenceView.as_view(),
        name="quality-of-evidence",
    ),
    path(
        "review/<int:pk>/review-method/",
        AddReviewMethodView.as_view(),
        name="review-method",
    ),
    path(
        "review/<int:pk>/iar-period/",
        AddIarPeriodView.as_view(),
        name="iar-period",
    ),
    path(
        "review/<int:pk>/company-details/",
        AddCompanyDetailsView.as_view(),
        name="company-details",
    ),
    path(
        "review/<int:pk>/create-report/",
        CreateReportView.as_view(),
        name="create-report",
    ),
    path(
        "review/<int:pk>/show-report-confirmation/",
        ShowReportConfirmation.as_view(),
        name="show-report-confirmation",
    ),
    path(
        "review/<int:pk>/<int:version>/show-report/",
        ShowReportView.as_view(),
        name="show-report",
    ),
    path(
        "review/<int:pk>/<int:version>/download-report/",
        DownloadReport.as_view(),
        name="download-report",
    ),
    path(
        "review/<int:pk>/<int:version>/download-excel-report/",
        DownloadExcelReport.as_view(),
        name="download-excel-report",
    ),
    path("tip/", include(tip_paths)),
]

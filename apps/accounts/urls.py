from django.contrib.auth.views import LogoutView
from django.urls import path

from . import otp_views, otp_preference_views, otp_stepup_views

from . import administrator_invitations, views, personnel_views, personnel_branch_views, business_user_views

from . import personnel_acceptance, personnel_invitation_views, personnel_lifecycle_views

from . import personnel_permission_views, appearance_views, personnel_import_views, personnel_bulk_invitation_views

app_name = "accounts"

urlpatterns = [
    path("my-permissions/purchases/<int:pk>/", personnel_permission_views.staff_order, name="staff_order"),
    path("my-permissions/inventory/<slug:operation>/", personnel_permission_views.staff_stock, name="staff_stock"),
    path("my-permissions/expenses/add/", personnel_permission_views.staff_expense, name="staff_expense"),
    path("my-permissions/expenses/<int:pk>/edit/", personnel_permission_views.staff_expense, name="staff_expense_edit"),
    path("my-permissions/", personnel_permission_views.my_permissions, name="my_permissions"),
    path("my-permissions/<slug:module>/", personnel_permission_views.branch_records, name="branch_records"),
    path('personnel/bulk-invitations/', personnel_bulk_invitation_views.manage, name='personnel_bulk_invitations'),
    path('personnel/import/', personnel_import_views.manage, name='personnel_import'),
    path('personnel/import/template/', personnel_import_views.template, name='personnel_import_template'),
    path('personnel/import/history/', personnel_import_views.history, name='personnel_import_history'),
    path('personnel/import/history/<int:pk>/rejected/', personnel_import_views.rejected, name='personnel_import_rejected'),
    path('profile/appearance/', appearance_views.appearance, name='appearance'),
    path("personnel/<int:pk>/permissions/", personnel_permission_views.manage, name="personnel_permissions"),
    path("personnel/<int:pk>/lifecycle/", personnel_lifecycle_views.manage, name="personnel_lifecycle"),
    path("personnel/<int:pk>/invitation/", personnel_invitation_views.manage, name="personnel_invitation"),
    path("accept-assisted/", personnel_acceptance.accept_assisted, name="accept_assisted"),
    path("accept-personnel/", personnel_acceptance.accept, name="accept_personnel"),
    path("business-users/<int:pk>/invite/", administrator_invitations.invite, name="invite_administrator"),
    path("business-users/<int:pk>/invitations/<int:invite_pk>/cancel/",
         administrator_invitations.cancel, name="cancel_administrator_invitation"),
    path("accept-administrator/", administrator_invitations.accept, name="accept_administrator"),
    path("login/", views.LoginView.as_view(), name="login"),
    path("login/verify/", otp_views.verify_login, name="otp_verify"),
    path("logout/", LogoutView.as_view(), name="logout"),

    path("profile/photo/update/", views.profile_photo_update, name="profile_photo_update"),
    path("profile/photo/", views.profile_photo, name="profile_photo"),
    path("profile/security/otp/", otp_preference_views.change_preference, name="otp_preference"),
    path("profile/security/otp/disable/", otp_stepup_views.start_disable, name="otp_disable_start"),
    path("profile/security/otp/disable/verify/", otp_stepup_views.verify_disable, name="otp_disable_verify"),
    path("profile/", views.profile, name="profile"),
    path("password/change/", views.PasswordChangeView.as_view(), name="password_change"),
    path("password/reset/", views.PasswordResetView.as_view(), name="password_reset"),
    path("password/reset/sent/", views.PasswordResetDoneView.as_view(), name="password_reset_done"),
    path("reset/<uidb64>/<token>/", views.PasswordResetConfirmView.as_view(), name="password_reset_confirm"),
    path("reset/done/", views.PasswordResetCompleteView.as_view(), name="password_reset_complete"),

    path("sessions/", views.my_sessions, name="sessions"),
    path("sessions/revoke-others/", views.revoke_other_sessions, name="session_revoke_others"),
    path("sessions/<str:key>/revoke/", views.revoke_session, name="session_revoke"),

    path("personnel/new/", personnel_views.personnel_create, name="personnel_create"),
    path("personnel/<int:pk>/photo/", personnel_views.personnel_photo, name="personnel_photo"),
    path("personnel/<int:pk>/branches/", personnel_branch_views.personnel_branches, name="personnel_branches"),
    path("personnel/<int:pk>/edit/", personnel_views.personnel_edit, name="personnel_edit"),
    path("personnel/", personnel_views.personnel_list, name="personnel_list"),
    path("business-users/", business_user_views.business_user_list, name="business_user_list"),
    path("users/", views.user_list, name="user_list"),
    path("users/new/", views.user_create, name="user_create"),
    path("users/<int:pk>/edit/", views.user_edit, name="user_edit"),
    path("users/<int:pk>/toggle/", views.user_toggle_active, name="user_toggle"),

    path("roles/", views.role_list, name="role_list"),
    path("roles/<int:pk>/edit/", views.role_edit, name="role_edit"),
    path("login-history/", views.login_history, name="login_history"),
]

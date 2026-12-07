from unittest.mock import patch

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from auth_app.models import kozUser
from client_app.models import Maintenance


class MaintenanceEmailTaskTests(TestCase):
    def setUp(self):
        self.commercial = kozUser.objects.create_user(
            email="commercial@example.com",
            nom_complet="Commercial Test",
            telephone="770000001",
            password="test-password",
            role="commercial",
        )
        self.client_user = kozUser.objects.create_user(
            email="client@example.com",
            nom_complet="Client Test",
            telephone="770000002",
            password="test-password",
            role="client",
        )
        self.client.force_login(self.commercial)

    def _maintenance_form_data(self):
        maintenance_date = timezone.localtime().date().isoformat()
        return {
            "client": self.client_user.pk,
            "origine": "externe",
            "marque": "Toyota",
            "modele": "Corolla",
            "annee": "2020",
            "type_maintenance": "vidange",
            "priorite": "normale",
            "date_prevue": maintenance_date,
            "date_prochaine": maintenance_date,
            "date_derniere": "",
            "kilometrage_actuel": "50000",
            "kilometrage_prochain": "55000",
            "kilometrage_dernier": "",
            "montant_estime": "",
        }

    def test_create_schedules_email_after_transaction_commit(self):
        with patch("commercial_app.views.send_email_task.delay") as send_task:
            with self.captureOnCommitCallbacks(execute=False) as callbacks:
                response = self.client.post(
                    reverse("commercial_app:maintenance-create"),
                    self._maintenance_form_data(),
                )

            self.assertEqual(response.status_code, 200)
            self.assertEqual(len(callbacks), 1)
            send_task.assert_not_called()

            callbacks[0]()

        send_task.assert_called_once()
        task_kwargs = send_task.call_args.kwargs
        self.assertEqual(task_kwargs["recipient_list"], [self.client_user.email])
        self.assertIn("Programme de maintenance", task_kwargs["html_message"])

    def test_update_schedules_email_after_transaction_commit(self):
        maintenance = Maintenance.objects.create(
            client=self.client_user,
            origine="externe",
            marque="Toyota",
            modele="Corolla",
            annee=2020,
            type_maintenance="vidange",
            statut="en_attente",
            date_prevue=timezone.now(),
            date_prochaine=timezone.now(),
            kilometrage_actuel=50000,
            kilometrage_prochain=55000,
        )

        with patch("commercial_app.views.send_email_task.delay") as send_task:
            with self.captureOnCommitCallbacks(execute=False) as callbacks:
                response = self.client.post(
                    reverse(
                        "commercial_app:maintenance-update",
                        kwargs={"pk": maintenance.pk},
                    ),
                    self._maintenance_form_data(),
                )

            self.assertEqual(response.status_code, 200)
            self.assertEqual(len(callbacks), 1)
            send_task.assert_not_called()

            callbacks[0]()

        send_task.assert_called_once()
        task_kwargs = send_task.call_args.kwargs
        self.assertEqual(task_kwargs["recipient_list"], [self.client_user.email])
        self.assertIn("Mise à jour de votre maintenance", task_kwargs["html_message"])
        maintenance.refresh_from_db()
        self.assertEqual(maintenance.statut, "planifiee")

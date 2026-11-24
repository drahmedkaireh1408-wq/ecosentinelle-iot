"""Administration des utilisateurs et de leurs rôles."""


def test_admin_can_list_add_change_role_and_delete(api):
    api.register_admin()
    r = api.post("/api/users", {"name": "Ali Test", "email": "ali@test.dj", "role": "Utilisateur"})
    assert r.status_code == 201 and len(r.get_json()["temp"]) >= 8
    users = api.get("/api/users").get_json()["users"]
    assert [u["email"] for u in users] == ["amina@test.dj", "ali@test.dj"]
    ali = next(u for u in users if u["email"] == "ali@test.dj")
    r = api.patch(f"/api/users/{ali['id']}", {"role": "Administrateur"})
    assert r.status_code == 200 and r.get_json()["user"]["role"] == "Administrateur"
    assert api.patch(f"/api/users/{ali['id']}", {"role": "superviseur"}).status_code == 400
    assert api.delete(f"/api/users/{ali['id']}").status_code == 200
    assert len(api.get("/api/users").get_json()["users"]) == 1


def test_last_admin_is_protected(api):
    me = api.register_admin().get_json()["user"]
    assert api.delete(f"/api/users/{me['id']}").status_code == 400
    r = api.patch(f"/api/users/{me['id']}", {"role": "Utilisateur"})
    assert r.status_code == 403 and r.get_json()["code"] == "self_role"     # propre rôle : jamais par l'API


def test_regular_user_forbidden(api):
    api.register()
    assert api.get("/api/users").status_code == 403
    assert api.post("/api/users", {"name": "Ali Test", "email": "ali@test.dj"}).status_code == 403


def test_anonymous_unauthorized(client):
    assert client.get("/api/users").status_code == 401

import unittest
from portable.workspace_origin import WorkspaceOrigin,plan_workspace_provisioning,repository_identity
SHA="a"*40
def make(**changes):
 v={"repository":"acme/product","source_type":"branch","source_ref":"feature/work","source_sha":SHA,"task_id":"task-1","credential_scope_id":"repo-readwrite","workspace_host":"local","isolation_adapter":"git-worktree","allowed_paths":["src","tests/**"]}
 v.update(changes);return WorkspaceOrigin.from_mapping(v)
class WorkspaceOriginTests(unittest.TestCase):
 def test_identity_normalization(self):
  expected="github.com/acme/product"
  for value in ("acme/product","github.com/acme/product","https://github.com/Acme/Product.git","git@github.com:Acme/Product.git","ssh://git@github.com/Acme/Product.git"): self.assertEqual(repository_identity(value),expected)
 def test_rejects_credentials_query_extra_path(self):
  for value in ("https://user:secret@github.com/acme/product.git","https://github.com/acme/product?ref=main","https://github.com/acme/product/extra","https://github.com/acme","ssh://git:secret@github.com/acme/product"):
   with self.subTest(value=value),self.assertRaises(ValueError): repository_identity(value)
 def test_sha_and_commit_ref_pinned(self):
  self.assertEqual(make().source_sha,SHA)
  with self.assertRaisesRegex(ValueError,"must match"): make(source_type="commit",source_ref="b"*40,source_sha=SHA)
  with self.assertRaisesRegex(ValueError,"lowercase"): make(source_sha="A"*40)
 def test_pr_ref_is_canonical(self):
  self.assertEqual(make(source_type="pull_request",source_ref="refs/pull/7/head").source_ref,"refs/pull/7/head")
  with self.assertRaisesRegex(ValueError,"refs/pull"): make(source_type="pull_request",source_ref="pull/7")
 def test_task_branch_requires_parent(self):
  with self.assertRaisesRegex(ValueError,"parent task"): make(source_type="task_branch")
  self.assertEqual(make(source_type="task_branch",parent_task_ids=("parent-1",)).parent_task_ids,("parent-1",))
 def test_paths_parents_and_secret_identifier_fail_closed(self):
  for path in ("../outside","/absolute","src//bad","src/./bad","src"+chr(0)+"bad"):
   with self.subTest(path=path),self.assertRaises(ValueError): make(allowed_paths=[path])
  with self.assertRaisesRegex(ValueError,"unique"): make(parent_task_ids=("parent","parent"))
  with self.assertRaisesRegex(ValueError,"non-secret"): make(credential_scope_id="ghp_12345")
 def test_target_repository_branch_pair(self):
  with self.assertRaisesRegex(ValueError,"together"): make(target_repository="acme/other")
  self.assertEqual(make(target_repository="acme/other",target_branch="main").target_repository,"github.com/acme/other")
 def test_deterministic_admission_kind_and_key(self):
  same=plan_workspace_provisioning(make(),checkout_repository="acme/product")
  other=plan_workspace_provisioning(make(),checkout_repository="acme/auren")
  self.assertEqual(same.workspace_kind,"same_repository_worktree");self.assertEqual(other.workspace_kind,"isolated_clone")
  self.assertEqual(same.idempotency_key,plan_workspace_provisioning(make(),checkout_repository="acme/product").idempotency_key)
  self.assertNotEqual(same.idempotency_key,other.idempotency_key)
 def test_payload_round_trip_preserves_normalized_repo_and_target(self):
  item=make(target_repository="acme/other",target_branch="main")
  self.assertEqual(WorkspaceOrigin.from_mapping(item.payload()).digest,item.digest)
 def test_digest_tracks_pinned_sha(self):
  self.assertNotEqual(make().digest,make(source_sha="b"*40).digest)
if __name__=="__main__": unittest.main()

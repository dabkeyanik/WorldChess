import { createClient } from '@supabase/supabase-js';

export const supabase = createClient(
  'https://htlmgcyiumdpqxdyvocw.supabase.co',
  'eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJpc3MiOiJzdXBhYmFzZSIsInJlZiI6Imh0bG1nY3lpdW1kcHF4ZHl2b2N3Iiwicm9sZSI6ImFub24iLCJpYXQiOjE3Nzk4MTk2MzIsImV4cCI6MjA5NTM5NTYzMn0.6BTPjrnjVPsvehjDDb0DeT_z9n3q4sngYrU6fZmzrE0',
);

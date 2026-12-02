namespace AiTradingRace.Domain.Entities;

/// <summary>
/// Represents user roles for authorization.
/// </summary>
public enum UserRole
{
    /// <summary>Can read evidence and request research notes.</summary>
    User = 0,
    
    /// <summary>Can also create experiments, start or cancel runs and trigger admin jobs.</summary>
    Operator = 1,
    
    /// <summary>Full administrative access.</summary>
    Admin = 2
}
